describe("Git development in a transferred Helpdesk ticket", () => {
  it("previews the selected project and branch before creating it", () => {
    cy.viewport(1440, 960);
    cy.task("seedTask", null, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      const identity = {doctype: "HD Ticket", name: String(data.ticket)};
      const mapping = name => ({name, gitlab_project_path: "test/" + name});
      const template = "bugfix/{key}";
      const newName = "bugfix/" + data.key;
      const branch = {name: "branch", artifact_name: newName, artifact_type_label: "Branch", artifact_status_label: "Active"};
      const panel = {
        branch_mapping_options: [mapping("first"), mapping("second")],
        default_mapping_name: "first", default_base_branch: "main", default_branch_template: "feature/{key}",
        available_base_branches: ["main"], branch_preview: {branch_name: "feature/" + data.key},
        grouped_artifacts: {},
        summary: {development_status_label: "In progress", last_pipeline_status: "failed",
          last_deployment_status: "success", discrepancy_badges: [{code: "fixture", label: "Pipeline failed"}]},
      };
      cy.intercept("POST", "**/helpdesk.api.ticket.project_context*", request => {
        request.continue(response => {
          expect(response.statusCode).to.equal(200);
          response.body.message.git = true;
        });
      });
      let canCreate = false;
      let created = false;
      cy.intercept("POST", "**/helpdesk.issue_migration.git.get_panel*", request => {
        expect(request.body).to.include(identity);
        request.reply({message: {...panel, can_create_branch: canCreate,
          grouped_artifacts: created ? {second: {artifacts_by_type: {branch: [branch]}}} : {}}});
      }).as("panel");
      cy.intercept("POST", "**/helpdesk.issue_migration.git.options*", request => {
        expect(request.body).to.include({...identity, mapping_name: "second"});
        request.reply({message: {branch_template: "feature/{key}", base_branch: "develop",
          available_base_branches: ["develop"], branch_preview: {branch_name: "feature/" + data.key}}});
      }).as("options");
      const params = {...identity, mapping_name: "second", branch_template: template, base_branch: "develop"};
      cy.intercept("POST", "**/helpdesk.issue_migration.git.preview*", request => {
        expect(request.body).to.include(params);
        request.reply({message: {branch_name: newName}});
      }).as("preview");
      cy.intercept("POST", "**/helpdesk.issue_migration.git.create*", request => {
        expect(request.body).to.include(params);
        created = true;
        request.reply({message: {branch_name: newName}});
      }).as("created");
      cy.visit("/app/issue/" + data.key);
      cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/tickets/" + data.ticket);
      cy.contains("summary", "Development", {timeout: 60000}).click();
      cy.wait("@panel", {requestTimeout: 60000});
      cy.get('[data-testid="ticket-git-summary"]').should("contain.text", "Pipeline failed");
      cy.contains("button", "Create Branch").should("not.exist");
      cy.then(() => { canCreate = true; });
      cy.contains("summary", "Development").click();
      cy.contains("summary", "Development").click();
      cy.wait("@panel", {requestTimeout: 60000});
      cy.contains("button", "Create Branch").click();
      cy.get('[data-testid="ticket-git-branch"] select[name="mapping"]').select("second");
      cy.wait("@options");
      cy.get('[data-testid="ticket-git-branch"] input[name="branch_template"]').clear().type(template,
        {parseSpecialCharSequences: false});
      cy.contains('[role="dialog"] button', /^Create$/).should("be.disabled");
      cy.contains('[role="dialog"] button', /^Preview$/).click();
      cy.wait("@preview");
      cy.get('[data-testid="ticket-git-branch"]').should("contain.text", newName);
      cy.contains('[role="dialog"] button', /^Create$/).click();
      cy.wait("@created");
      cy.wait("@panel");
      cy.contains("li", newName).should("be.visible");
    });
  });
});
