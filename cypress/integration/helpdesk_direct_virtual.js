describe("Virtual Task for a ticket opened in Helpdesk", () => {
  it("links a project in Helpdesk and synchronizes the same Task in both directions", () => {
    cy.viewport(1440, 960);
    cy.task("seedNativeVirtual", true, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.intercept("**/helpdesk.api.ticket.project_context*").as("projectContext");
      cy.intercept("POST", "**/helpdesk.issue_migration.virtual_task.set_project*").as("setProject");
      cy.visit("/helpdesk/tickets/" + data.native_ticket);
      cy.wait("@projectContext", {requestTimeout: 90000}).its("response").should(response => {
        expect(response.statusCode).to.equal(200);
        expect(response.body.message.can_link_project).to.equal(true);
      });
      cy.intercept("POST", "**/frappe.desk.search.search_link*", request => {
        if (request.body.doctype === "Project" && request.body.txt === data.key) {
          request.alias = "projectSearch";
        }
      });
      cy.get('[data-testid="ticket-reference"]').contains("button", "Select Project").click();
      cy.focused().should("match", 'input[role="combobox"]').type(data.key, {delay: 0});
      cy.wait("@projectSearch", {requestTimeout: 90000}).its("response").should(response => {
        expect(response.statusCode).to.equal(200);
        expect(response.body.message.some(option => option.value === data.key)).to.equal(true);
      });
      cy.get('[role="listbox"]:visible').contains('[role="option"]', data.key).click();
      cy.get('[data-testid="ticket-reference"]').contains("button", /^Save$/).click();
      cy.wait("@setProject").then(({request, response}) => {
        expect(request.body).to.include({ticket: data.native_ticket, project: data.key});
        expect(response.statusCode).to.equal(200);
        const task = response.body.message;
        expect(task).to.be.a("string");
        const headers = {"X-Frappe-CSRF-Token": request.headers["x-frappe-csrf-token"]};
        const url = "/api/resource/Task/" + encodeURIComponent(task);
        cy.request(url).its("body.data").should("include", {project: data.key, type: "Issue"});
        cy.request({method: "PUT", url, headers, body: {priority: "High"}});
        const ticket = "/api/resource/HD Ticket/" + data.native_ticket;
        cy.request(ticket).its("body.data.priority").should("eq", "High");
        cy.request({method: "PUT", url: ticket, headers, body: {priority: "Low"}});
        cy.request(url).its("body.data.priority").should("eq", "Low");

        for (const due of ["2030-03-01", "2030-03-04", "2030-03-06"]) {
          const subject = data.key + " " + due;
          cy.window().then({timeout: 60000}, win => {
            async function write(endpoint, values) {
              const response = await win.fetch(endpoint, {
                method: "PUT",
                credentials: "same-origin",
                headers: {...headers, "Content-Type": "application/json"},
                body: JSON.stringify(values),
              });
              const result = await response.json();
              return {status: response.status, exception: result.exc_type};
            }
            return Promise.all([write(ticket, {subject}), write(url, {exp_end_date: due})]);
          }).then(results => {
            expect(results, "concurrent ticket and task saves").to.deep.equal([
              {status: 200, exception: undefined},
              {status: 200, exception: undefined},
            ]);
          });
          cy.request(ticket).its("body.data.subject").should("eq", subject);
          cy.request(url).its("body.data").should("include", {
            name: task, project: data.key, subject, exp_end_date: due,
          });
          cy.request({
            url: "/api/method/helpdesk.api.ticket.project_context",
            qs: {ticket: data.native_ticket},
          }).its("body.message").should("include", {project: data.key, expected: due});
        }

        cy.request({
          method: "POST",
          url: "/api/method/frappe.client.set_value",
          headers,
          failOnStatusCode: false,
          body: {
            doctype: "HD Ticket",
            name: data.native_ticket,
            fieldname: {
              subject: data.key + " stale",
              __hd_previous: {subject: data.key + " 2030-03-04"},
            },
          },
        }).its("body.exc_type").should("eq", "TimestampMismatchError");
        cy.request(ticket).its("body.data.subject").should("eq", data.key + " 2030-03-06");
        cy.request(url).its("body.data.subject").should("eq", data.key + " 2030-03-06");

        cy.visit("/app/task/" + encodeURIComponent(task));
        cy.location("pathname").should("eq", "/helpdesk/tickets/" + data.native_ticket);

        const resolution = '[data-testid="ticket-resolution"]';
        const result = data.key + " confirmed resolution";
        cy.intercept("POST", "**/frappe.client.set_value*", request => {
          if (request.body?.doctype === "HD Ticket" && request.body.fieldname?.status === "Resolved") {
            request.alias = "setStatus";
          }
        });
        cy.intercept("POST", "**/helpdesk.issue_migration.project.set_resolution*").as("saveResolution");
        cy.contains("button", /^Open$/).click();
        cy.contains('[role="menuitem"]', /^Resolved$/).click();
        cy.wait("@setStatus").its("response.body.exc_type").should("eq", "ValidationError");
        cy.contains("A resolution is required.").should("be.visible");
        cy.request(url).its("body.data.status").should("eq", "Open");

        cy.contains(resolution + " button", "Edit Resolution").click();
        cy.get(resolution + " .tiptap[contenteditable=true]").type(result);
        cy.contains(resolution + " button", "Save Resolution").click();
        cy.wait("@saveResolution").its("response.statusCode").should("eq", 200);
        cy.contains(resolution, result).should("be.visible");
        cy.contains("button", /^Open$/).click();
        cy.contains('[role="menuitem"]', /^Resolved$/).click();
        cy.wait("@setStatus").its("response.statusCode").should("eq", 200);
        cy.request(url).its("body.data.status").should("eq", "Pending Review");
      });
    });
  });
});
