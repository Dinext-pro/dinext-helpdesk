describe("Virtual Task for a new Helpdesk ticket", () => {
  it("opens the native ticket from Task and Kanban, syncs its plan and opens workload", () => {
    cy.viewport(1440, 960);
    cy.task("seedNativeVirtual", null, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.intercept("**/helpdesk.api.ticket.project_context*").as("projectContext");
      cy.visit("/app/task/" + encodeURIComponent(data.native_task));
      cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/tickets/" + data.native_ticket);
      cy.wait("@projectContext", {requestTimeout: 90000}).its("response").should(response => {
        expect(response.statusCode).to.equal(200);
        expect(response.body.message).to.include({project: data.key, can_edit_date: true});
      });
      cy.intercept("POST", "**/helpdesk.issue_migration.project.set_expected_date*").as("planning");
      const dateInput = () => cy.contains("label", "Expected Resolution Date").find("input[type=date]");
      const saveDate = () => dateInput().closest("form").contains("button", /^Save$/).click();
      dateInput().type(data.overdue_date);
      saveDate();
      cy.wait("@planning").its("response").should(response => {
        expect(response.statusCode).to.equal(200);
        expect(response.body.message.overdue).to.equal(1);
      });
      cy.contains("span.text-ink-red-4", /^Overdue$/).scrollIntoView().should("be.visible");
      dateInput().clear().type("2030-02-04");
      saveDate();
      cy.wait("@planning").its("response.body.message").should("include", {expected: "2030-02-04", overdue: 1});
      cy.contains("span.text-ink-red-4", /^Overdue$/).scrollIntoView().should("be.visible");
      cy.request("/api/resource/Task/" + encodeURIComponent(data.native_task)).its("body.data")
        .should("include", {exp_end_date: "2030-02-04"});
      cy.intercept("POST", "**/helpdesk.issue_migration.project.workload_task_from_ticket*").as("workload");
      const stylesheetFailures = [];
      cy.intercept({resourceType: "stylesheet"}, request => {
        request.on("response", response => {
          if (response.statusCode >= 400) stylesheetFailures.push(request.url);
        });
      });
      cy.get('[data-testid="ticket-plan-workload"]').invoke("removeAttr", "target").click();
      cy.wait("@workload", {requestTimeout: 60000}).its("response.body.message")
        .should("include", {name: data.native_task, exp_end_date: "2030-02-04"});
      cy.contains(".modal.show .modal-title", "Workload assignment", {timeout: 90000}).should("be.visible");
      cy.location("pathname").should("eq", "/app/dinext");
      cy.get(".navbar").should("have.css", "display", "flex");
      cy.document().should(doc => {
        const links = [...doc.querySelectorAll('link[rel="stylesheet"]')];
        expect(links.length).to.be.greaterThan(0);
        expect(links.every(link => link.sheet)).to.equal(true);
        expect(stylesheetFailures).to.deep.equal([]);
      });

      cy.intercept("**/dinext_kanban.api.get_board_summary*").as("boardSummary");
      cy.visit("/app/task/view/kanban/" + encodeURIComponent("Все задачи") + "?project=" + data.key);
      cy.wait("@boardSummary", {requestTimeout: 90000}).its("response.statusCode").should("eq", 200);
      const lane = () => cy.get('#kanbanapp [data-lane-key=""] .swimlane-lane-sticky', {timeout: 90000});
      lane().then(header => {
        if (header.attr("aria-expanded") === "false") lane().click();
      });
      lane().should("have.attr", "aria-expanded", "true");
      const card = () => cy.get(`#kanbanapp article.kanban-card[data-card-name="${data.native_task}"]`,
        {timeout: 90000});
      card().should("contain.text", data.key + " native virtual").scrollIntoView();
      card().dblclick();
      cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/tickets/" + data.native_ticket);
      cy.get('[data-testid="ticket-plan-workload"]', {timeout: 60000}).should("be.visible");

      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.other, pwd: data.password}});
      cy.request({url: "/helpdesk", log: false}).then(({body}) => {
        const token = body.match(/window\["csrf_token"\]\s*=\s*"([^"]+)"/)?.[1];
        expect(Boolean(token), "CSRF token for the new session").to.equal(true);
        cy.request({
          method: "POST",
          url: "/api/method/helpdesk.issue_migration.navigation.virtual_task_destination",
          headers: {"X-Frappe-CSRF-Token": token},
          body: {task: data.native_task},
          log: false,
        }).then(({body}) => expect(body.message).not.to.be.ok);
      });
    });
  });
});
