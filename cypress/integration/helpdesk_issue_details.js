describe("Issue identification and participants in Helpdesk", () => {
  it("edits both tables and preserves the changes on reload", () => {
    cy.viewport(1440, 960);
    cy.task("seedIssueDetails", null, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      const identification = '[data-testid="ticket-identification"]';
      const participants = '[data-testid="ticket-participants"]';
      cy.intercept("POST", "**/helpdesk.issue_migration.issue_details.change*").as("change");
      cy.visit("/app/issue/" + data.key);
      cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/tickets/" + data.ticket);
      cy.get(identification + " summary", {timeout: 60000}).click();
      cy.contains(identification + " button", "Edit").click();
      cy.get(identification + ' input[name="code"]').clear().type("Corrected key");
      cy.contains(identification + " button", "Save").click();
      cy.wait("@change").its("response.statusCode").should("eq", 200);
      cy.contains(identification + " li", "Corrected key").should("be.visible");
      cy.get(participants + " summary").click();
      cy.contains(participants + " button", "Edit").click();
      cy.get(participants + ' select[name="role"]').select(1);
      cy.contains(participants + " button", "Save").click();
      cy.wait("@change").then(({response}) => {
        expect(response.statusCode).to.equal(200);
        const row = response.body.message.participants[0];
        expect(row).to.include({name: data.participant, participant: data.owner});
        expect(row.role).to.equal(response.body.message.participant_roles[1]);
        cy.wrap(row.role).as("role");
      });
      cy.viewport(480, 800);
      cy.reload();
      cy.contains('[role="tab"]', "Details", {timeout: 60000}).click();
      cy.get(identification + " summary", {timeout: 60000}).click();
      cy.contains(identification + " li", "Corrected key").should("be.visible");
      cy.get(participants + " summary").click();
      cy.get("@role").then(role => cy.contains(participants + " li", role).should("be.visible"));
    });
  });
});
