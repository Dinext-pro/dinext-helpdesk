describe("Virtual Task for a ticket opened in Helpdesk", () => {
  it("links a project in Helpdesk and synchronizes the same Task in both directions", () => {
    cy.viewport(1440, 960);
    cy.task("seedNativeVirtual", true, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.visit("/helpdesk/tickets/" + data.native_ticket);
      cy.intercept("POST", "**/helpdesk.issue_migration.virtual_task.set_project*").as("setProject");
      cy.get('[data-testid="ticket-reference"]').contains("button", "Select Project").click();
      cy.get('input[role="combobox"]:visible').last().type(data.key);
      cy.get('[role="option"]').contains(data.key).click();
      cy.get('[data-testid="ticket-reference"]').contains("button", /^Save$/).click();
      cy.wait("@setProject").then(({request, response}) => {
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
