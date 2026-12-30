describe("Ordinary tasks from Helpdesk", () => {
  it("opens an ERPNext draft, saves it and follows the project link", () => {
    cy.viewport(1440, 960);
    cy.task("seedTask", null, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.request("/api/resource/Project/" + data.key).its("body.data.name").should("eq", data.key);
      cy.intercept("POST", "**/frappe.model.mapper.make_mapped_doc*").as("draft");
      cy.visit("/app/issue/" + data.key);
      cy.location("pathname", {timeout:90000}).should("eq", "/helpdesk/tickets/" + data.ticket);
      cy.get('[data-testid="ticket-reference"] a', {timeout:60000})
        .should("have.attr", "href", "/app/project/" + data.key);
      cy.get('[data-testid="ticket-plan-workload"]').should("not.exist");
      cy.get('[data-testid="ticket-response-resolution"] summary').click();
      cy.get('[data-testid="ticket-response-resolution"]').should("contain.text", "User Resolution Time")
        .and("contain.text", "360 seconds");
      cy.get('[data-testid="create-issue-task"]', {timeout:60000})
        .should("have.attr", "href", "/app/task?dinext_task_from_ticket=" + data.ticket).click();
      cy.wait("@draft", {requestTimeout:60000}).then(({response}) => {
        expect(response.statusCode).to.equal(200);
        expect(response.body.message).to.include({issue:data.key, project:data.key, subject:data.key});
        expect(response.body.message.type).not.to.equal("Issue");
      });
      cy.location("pathname", {timeout:60000}).should("include", "/app/task/new-task-");
      const subject = () => cy.get('.form-layout input[data-fieldname="subject"]:visible', {timeout:60000});
      cy.window().its("cur_frm.doc.subject").should("eq", data.key);
      cy.window().then(win => new Cypress.Promise(resolve => win.frappe.after_ajax(resolve)));
      subject().should(input => {
        const win = input[0].ownerDocument.defaultView;
        expect(win.cur_frm.fields_dict.subject.$input[0]).to.equal(input[0]);
        expect(input.val()).to.eq(data.key);
      }).type("{end} follow-up");
      subject().should("have.value", data.key + " follow-up").trigger("change");
      cy.window().its("cur_frm.doc.subject").should("eq", data.key + " follow-up");
      cy.intercept("POST", "**/frappe.desk.form.save.savedocs*").as("save");
      cy.window().then(win => {
        // Use the same form save action while the Desk toolbar is being redrawn.
        return win.cur_frm.save();
      });
      cy.wait("@save").its("response.statusCode").should("eq", 200);
      cy.location("pathname").should("not.include", "new-task-").then(path => {
        const name = path.split("/").pop();
        cy.request("/api/resource/Task/" + name).then(({body}) => {
          expect(body.data).to.include({issue:data.key, project:data.key, subject:data.key + " follow-up"});
          expect(body.data.type).not.to.equal("Issue");
          expect(body.data.custom_linked_issue).not.to.be.ok;
        });
        cy.visit("/app/issue/" + data.key);
        cy.contains("summary", "Tasks", {timeout:60000}).click();
        cy.contains('a[href="/app/task/' + name + '"]', data.key + " follow-up").should("be.visible");
      });
    });
  });
});
