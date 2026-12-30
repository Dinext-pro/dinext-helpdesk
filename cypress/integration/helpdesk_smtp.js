describe("Migrated ticket in the agent queue", () => {
  it("handles the ticket from the queue through resolution and restores the work to Issue", () => {
    cy.viewport(1440, 960);
    cy.task("seedSmtp", null, {log: false}).then(data => {
      const resolution = '[data-testid="ticket-resolution"]';
      const result = data.key + " confirmed resolution";
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.other, pwd: data.password}});
      cy.request({
        method: "POST",
        url: "/api/method/helpdesk.issue_migration.project.set_resolution",
        body: {ticket: data.ticket, value: result, revision: "0"},
        failOnStatusCode: false,
      }).its("status").should("eq", 403);
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.intercept("POST", "**/frappe.client.set_value*").as("updateTicket");
      cy.intercept("POST", "**/helpdesk.issue_migration.project.set_resolution*").as("saveResolution");
      cy.intercept("POST", "**/helpdesk.issue_migration.project.set_expected_date*").as("planning");
      cy.intercept("POST", "**/frappe.desk.form.assign_to.add*").as("assign");
      cy.intercept("POST", "**/run_doc_method*", request => {
        if (request.body.method === "new_comment") request.alias = "note";
      });
      cy.visit("/helpdesk/tickets", {
        onBeforeLoad(window) {
          window.localStorage.setItem("from-email", data.sender);
          window.localStorage.setItem("theme", "light");
        },
      });
      cy.contains("span", new RegExp("^" + data.key + "$"), {timeout: 90000}).click();
      cy.location("pathname").should("eq", "/helpdesk/tickets/" + data.ticket);
      cy.contains(".breadcrumbs", data.key, {timeout: 90000}).should("be.visible");
      cy.get("html").should("have.attr", "data-theme", "light");
      cy.contains("button", /^Open$/).click();
      cy.contains('[role="menuitem"]', /^Resolved$/).click();
      cy.wait("@updateTicket").its("response.body.exc_type").should("eq", "ValidationError");
      cy.contains("A resolution is required.").should("be.visible");

      cy.contains("button", "Set Assignee...").click();
      cy.get('input[placeholder="Search agents..."]').type(data.key);
      cy.get('input[placeholder="Search agents..."]').closest('[data-slot="content"]')
        .contains("button", data.key).click();
      cy.get('input[placeholder="Search agents..."]').type("{esc}");
      cy.wait("@assign").its("response.statusCode").should("eq", 200);
      cy.request({url: "/api/method/helpdesk.helpdesk.doctype.hd_ticket.api.get_ticket_assignees",
        qs: {ticket: data.ticket}})
        .its("body.message").should(assignees => expect(assignees.map(row => row.name)).to.deep.eq([data.owner]));

      cy.contains("span", /^Priority$/).closest(".shrink-0.truncate").next()
        .find('input[data-slot="input"]').click().type("{selectall}Medium");
      cy.contains('[data-slot="item"]', "Medium").click();
      cy.wait("@updateTicket").its("response.statusCode").should("eq", 200);
      cy.request("/api/resource/HD%20Ticket/" + data.ticket).its("body.data.priority").should("eq", "Medium");
      cy.contains("label", "Expected Resolution Date").find("input[type=date]").type("2030-02-04");
      cy.contains("form button", /^Save$/).click();
      cy.wait("@planning").its("response.statusCode").should("eq", 200);
      cy.contains(resolution + " button", "Edit Resolution").click();
      cy.get(resolution + " .tiptap[contenteditable=true]").type(result);
      cy.contains(resolution + " button", "Save Resolution").click();
      cy.wait("@saveResolution").its("response.statusCode").should("eq", 200);
      cy.contains(resolution, result).should("be.visible");

      cy.contains(".comm-area button", /^Comment$/).click();
      cy.get(".comm-area .tiptap[contenteditable=true]:visible")
        .type(data.key + " internal note{ctrl}{enter}");
      cy.wait("@note").its("response.statusCode").should("eq", 200);
      cy.contains(data.key + " internal note").should("be.visible");
      cy.contains(".comm-area button", /^Reply$/).click();
      cy.get(".comm-area .tiptap[contenteditable=true]:visible").type(data.key + " agent SMTP reply");
      cy.intercept("POST", "**/run_doc_method*", request => {
        if (request.body.method !== "reply_via_agent") return;
        const args = typeof request.body.args === "string" ? JSON.parse(request.body.args) : request.body.args;
        if (args?.from_email?.email_id !== data.sender || args?.from_email?.email_account !== data.account
            || args?.to !== data.owner || args.cc || args.bcc) {
          request.destroy();
          throw new Error("The reply must use only the synthetic account and recipient");
        }
        request.alias = "reply";
      });
      cy.contains(".comm-area button", /^Send/).click();
      cy.wait("@reply").then(({request, response}) => {
        expect(request.body.method).to.equal("reply_via_agent");
        expect(response.statusCode).to.eq(200);
      });
      cy.task("sendSmtp").then(receipt => {
        expect(receipt.message_id).to.be.a("string").and.not.be.empty;
        cy.wrap(receipt).as("receipt");
      });

      cy.intercept("POST", "**/frappe.model.mapper.make_mapped_doc*").as("draft");
      cy.get('[data-testid="create-issue-task"]').click();
      cy.wait("@draft").its("response.body.message")
        .should("include", {issue: data.key, project: data.key, subject: data.key});
      cy.location("pathname", {timeout: 60000}).should("include", "/app/task/new-task-");
      cy.window().then(win => new Cypress.Promise(resolve => win.frappe.after_ajax(resolve)));
      const subject = () => cy.get('.form-layout input[data-fieldname="subject"]:visible', {timeout: 60000});
      subject().should("have.value", data.key).type("{end} follow-up");
      subject().should("have.value", data.key + " follow-up").trigger("change");
      cy.window().its("cur_frm.doc.subject").should("eq", data.key + " follow-up");
      cy.get('.form-layout select[data-fieldname="status"]:visible').select("Pending Review");
      cy.window().its("cur_frm.doc.status").should("eq", "Pending Review");
      cy.intercept("POST", "**/frappe.desk.form.save.savedocs*").as("saveTask");
      cy.window().then(window => window.cur_frm.save());
      cy.wait("@saveTask").its("response.statusCode").should("eq", 200);
      cy.location("pathname").should("not.include", "new-task-").then(path => {
        const name = path.split("/").pop();
        cy.request("/api/resource/Task/" + name).its("body.data")
          .should("include", {issue: data.key, project: data.key, subject: data.key + " follow-up"});
        cy.wrap(name).as("followup");
      });

      cy.viewport(480, 800);
      cy.visit("/app/issue/" + data.key, {
        onBeforeLoad(window) {
          window.localStorage.setItem("theme", "dark");
        },
      });
      cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/tickets/" + data.ticket);
      cy.get("html").should("have.attr", "data-theme", "dark");
      cy.contains('[role="tab"]', "Details", {timeout: 60000}).click();
      cy.contains(resolution, result).should("be.visible");
      cy.contains("summary", "Tasks").click();
      cy.get("@followup").then(name => {
        cy.contains('a[href="/app/task/' + name + '"]', data.key + " follow-up").should("be.visible");
      });
      cy.request("/api/resource/HD%20Ticket/" + data.ticket).then(({body}) => {
        cy.contains("button", new RegExp("^" + body.data.status + "$")).click();
        cy.contains('[role="menuitem"]', /^Resolved$/).click();
      });
      cy.wait("@updateTicket").its("response.statusCode").should("eq", 200);
      cy.contains("button", /^Resolved$/).should("be.visible");
      cy.get('[data-testid="ticket-response-resolution"] summary').click();
      cy.contains('[data-testid="ticket-response-resolution"] dt', "Resolution Date")
        .next("dd").should("not.be.empty");
      cy.contains('[role="tab"]', "Activity").click();
      cy.contains(data.key + " internal note").scrollIntoView().should("be.visible");
      cy.get("@receipt").then(receipt => {
        cy.get('[id="email:' + receipt.communication + '"] iframe').scrollIntoView().should(frame => {
          expect(frame[0].contentDocument?.body?.innerText).to.contain(data.key + " agent SMTP reply");
        });
      });
      cy.visit("/helpdesk/tickets");
      cy.location("pathname").should("eq", "/helpdesk/tickets");
      cy.get("@receipt").then(receipt => cy.task("reverseSmtp", receipt).should("eq", true));
      cy.viewport(1440, 960);
      cy.visit("/app/issue/" + data.key);
      cy.window().its("cur_frm.doc.name", {timeout: 90000}).should("eq", data.key);
    });
  });
});
