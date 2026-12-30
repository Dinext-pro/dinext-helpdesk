describe("Project workload from a transferred Helpdesk ticket", () => {
  it("opens the Desk dialog and saves workload for the linked virtual task", () => {
    cy.viewport(1440, 960);
    cy.task("seedWorkload", null, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.intercept("POST", "**/helpdesk.issue_migration.project.workload_task_from_ticket*").as("task");
      cy.intercept("POST", "**/project_workload_assignment.pwa_dates.bulk.bulk_process_pwa*").as("save");
      cy.visit("/app/issue/" + data.key);
      cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/tickets/" + data.ticket);
      cy.get('[data-testid="ticket-plan-workload"]', {timeout: 60000})
        .should("have.attr", "href", "/app/dinext?dinext_workload_from_ticket=" + data.ticket)
        .invoke("removeAttr", "target").click();
      cy.wait("@task", {requestTimeout: 60000}).then(({response}) => {
        expect(response.statusCode).to.equal(200);
        expect(response.body.message).to.include({name: data.key, project: data.key});
      });
      cy.location("pathname").should("eq", "/app/dinext");
      cy.contains(".modal.show .modal-title", "Workload assignment", {timeout: 90000}).should("be.visible");
      cy.get(`.modal.show [data-fieldname=pwa_rows] .grid-row[data-name="${data.key}"]`)
        .within(() => {
          cy.get(".data-row > .grid-static-col[data-fieldname=wl_value]").click();
          cy.get("input[data-fieldname=wl_value]:visible").clear().type("3").blur();
        });
      cy.contains(".modal.show .modal-footer button", /^Save$/).click();
      cy.wait("@save", {requestTimeout: 60000}).its("response.statusCode").should("eq", 200);
      cy.request({url: "/api/resource/Project%20Workload%20Assignment", qs: {
        fields: JSON.stringify(["task", "user", "role", "task_dates", "date_from", "date_to", "wl_value"]),
        filters: JSON.stringify({task: data.key, user: data.owner}),
      }}).its("body.data").should("deep.equal", [{
        task: data.key, user: data.owner, role: data.role, task_dates: 1,
        date_from: "2030-01-06", date_to: "2030-01-08", wl_value: 3,
      }]);
    });
  });
});
