describe("Project links during the Helpdesk transition", () => {
  it("opens the Project's migrated request through its existing Issue connection", () => {
    cy.viewport(1440, 960);
    cy.task("seedProjectMetrics", null, {log:false}).then(({key, owner, password}) => {
      cy.task("transferCabinet").then(({ticket}) => {
        cy.request({method:"POST", url:"/api/method/login", log:false, body:{usr:owner, pwd:password}});
        // Projects P&L checks the Worker schema when opening a Project in Desk.
        cy.request({
          url: "/api/method/frappe.client.get_value",
          qs: {doctype: "DocType", fieldname: "name", filters: JSON.stringify({name: "Worker"})},
        }).its("status").should("eq", 200);
        cy.intercept("POST", "**/helpdesk.issue_migration.metrics.project_issues*").as("projectIssues");
        cy.visit("/app/project/" + key);
        cy.window().its("frappe.boot.dinext_helpdesk_project_metrics").should("eq", true);
        cy.window().its("frappe.boot").should("not.have.property", "dinext_issue_cards");
        cy.get('.document-link[data-doctype="Issue"] .badge-link:visible', {timeout:90000}).first().click();
        const target = "/helpdesk/my-tickets/" + ticket;
        cy.contains(".modal.show tbody tr", key + " updated", {timeout:60000})
          .find("a").should("have.attr", "href", target);
        cy.get("@projectIssues.all").should(requests => {
          expect(requests.some(({response}) => response?.statusCode === 200 &&
            response.body.message?.rows?.some(row => row.url === target))).to.equal(true);
        });
        cy.contains(".modal.show tbody tr", key + " updated").find("a").click();
        cy.location("pathname", {timeout:90000}).should("eq", "/helpdesk/my-tickets/" + ticket);
        cy.task("reverseCabinet").should("eq", key + " updated");
      });
    });
  });
});
