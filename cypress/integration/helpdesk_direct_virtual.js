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
        cy.visit("/app/task/" + encodeURIComponent(task));
        cy.location("pathname").should("eq", "/helpdesk/tickets/" + data.native_ticket);
      });
    });
  });
});
