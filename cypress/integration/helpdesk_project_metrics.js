describe("Project links during the Helpdesk transition", () => {
  it("opens migrated and new requests through the Project's Issue connection", () => {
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
        cy.intercept("**/helpdesk.helpdesk.doctype.hd_ticket.api.get_one*").as("customerTicket");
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
        cy.location("pathname", {timeout:90000}).should("eq", target);
        cy.wait("@customerTicket", {requestTimeout:60000}).its("response.body.message")
          .should("include", {subject:key + " updated"});
        cy.contains(key + " updated", {timeout:90000}).should("be.visible");
        cy.visit("/app/project/" + key);
        cy.task("reverseCabinet").should("eq", key + " updated");
        cy.task("seedProjectHelpdeskTicket").then(({ticket: nativeTicket, subject}) => {
          cy.task("makeHelpdeskAgent");
          cy.request({method:"POST", url:"/api/method/login", log:false, body:{usr:owner, pwd:password}});
          cy.visit("/app/project/" + key);
          cy.window().its("frappe.boot.dinext_helpdesk_project_metrics").should("eq", true);
          cy.get('.document-link[data-doctype="Issue"] .badge-link:visible', {timeout:90000}).first().click();
          const nativeUrl = "/helpdesk/tickets/" + nativeTicket;
          cy.get("@projectIssues.all", {timeout:90000}).should(requests => {
            const result = requests.map(({response}) => response?.body?.message)
              .find(message => message?.rows?.some(row => row.url === nativeUrl));
            expect(result).to.exist;
            expect(result).to.include({count:2, open_count:1});
            expect(result.rows.map(row => row.url)).to.have.members(["/app/issue/" + key, nativeUrl]);
          });
          cy.contains(".modal.show tbody tr", subject, {timeout:60000})
            .find("a").should("have.attr", "href", nativeUrl).click();
          cy.location("pathname", {timeout:90000}).should("eq", nativeUrl);
          cy.contains(subject, {timeout:90000}).should("be.visible");
        });
      });
    });
  });
});
