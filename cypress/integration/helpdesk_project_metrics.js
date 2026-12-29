describe("Project links during the Helpdesk transition", () => {
  it("opens the Project's migrated request through its existing Issue connection", () => {
    cy.viewport(1440, 960);
    cy.task("seedProjectMetrics", null, {log:false}).then(({key, owner, password}) => {
      cy.task("transferCabinet").then(({ticket}) => {
        cy.request({method:"POST", url:"/api/method/login", log:false, body:{usr:owner, pwd:password}});
        cy.intercept("POST", "**/helpdesk.issue_migration.metrics.project_issues*", request => {
          if ([true, 1, "true", "1"].includes(request.body.details)) request.alias = "projectIssues";
        });
        cy.visit("/app/project/" + key);
        cy.window().its("frappe.boot.dinext_helpdesk_project_metrics").should("eq", true);
        cy.window().its("frappe.boot").should("not.have.property", "dinext_issue_cards");
        cy.get('.document-link[data-doctype="Issue"] .badge-link:visible', {timeout:90000}).first().click();
        cy.wait("@projectIssues", {requestTimeout:60000}).its("response.statusCode").should("eq", 200);
        cy.contains(".modal.show tbody tr", key + " updated", {timeout:60000}).find("a").click();
        cy.location("pathname", {timeout:90000}).should("eq", "/helpdesk/my-tickets/" + ticket);
        cy.task("reverseCabinet").should("eq", key + " updated");
      });
    });
  });
});
