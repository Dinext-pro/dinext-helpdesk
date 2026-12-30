describe("Development activity in a new Helpdesk ticket", () => {
  it("creates a branch and receives one build for a native ticket without a Task", () => {
    cy.viewport(1440, 960);
    cy.task("seedNativeGit", null, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.intercept("POST", "**/helpdesk.issue_migration.git.get_panel*").as("panel");
      cy.intercept("POST", "**/helpdesk.issue_migration.git.preview*").as("preview");
      cy.intercept("POST", "**/helpdesk.issue_migration.git.create*").as("created");
      const branch = "feature/HD-TICKET-" + data.native_ticket;
      cy.visit("/helpdesk/tickets/" + data.native_ticket);
      cy.contains("summary", "Development", {timeout: 60000}).click();
      cy.wait("@panel").its("response.body.message").should("include", {can_create_branch: true});
      cy.contains("button", "Create Branch").click();
      cy.contains('[role="dialog"] button', /^Preview$/).click();
      cy.wait("@preview").its("response.body.message.branch_name").should("eq", branch);
      cy.contains('[role="dialog"] button', /^Create$/).click();
      cy.wait("@created").its("response.body.message.branch_name").should("eq", branch);
      cy.wait("@panel");
      cy.contains("li", branch).should("be.visible");

      cy.task("deliverNativeGitBuild", branch).then(log => {
        expect(log).to.be.a("string");
        cy.task("deliverNativeGitBuild", branch).should("eq", log);
      });
      cy.contains("summary", "Development").click();
      cy.contains("summary", "Development").click();
      cy.wait("@panel").its("response.body.message.summary").should("include", {
        artifact_count: 2,
        last_pipeline_status: "success",
      });
      cy.get('[data-testid="ticket-git-summary"]').should("contain.text", "success");
    });
  });
});
