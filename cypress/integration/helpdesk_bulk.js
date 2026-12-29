describe("Background status updates", () => {
  it("reports the actual outcome of a mixed bulk closure", () => {
    cy.on("uncaught:exception", error => {
      // Chromium can defer observer deliveries while the bulk selection changes the table layout.
      if (error.message.includes("ResizeObserver loop completed with undelivered notifications")) return false;
    });
    cy.viewport(1440, 960);
    cy.task("seedBulk", null, {log: false}).then(data => {
      cy.task("setHelpdeskLanguage", {language: "ru"});
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.intercept("GET", "**/helpdesk.api.general.get_translations", request => {
        request.continue(response => response.setDelay(2500));
      });
      cy.intercept("POST", "**/helpdesk.api.ticket.bulk_edit").as("bulk");
      cy.intercept("GET", "**/helpdesk.api.ticket.bulk_edit_result?*").as("result");
      const filters = JSON.stringify([["subject", "like", data.key + "%"]]);
      cy.visit("/helpdesk/tickets?filters=" + encodeURIComponent(filters));
      cy.contains("span", data.key + "-19", {timeout: 90000}).should("exist");
      cy.get('[data-testid="ticket-list-header"] input[type="checkbox"]').click();
      cy.contains("button", /^Ответить$/).should("be.visible");
      cy.contains("button", /^Назначить$/).parent().find('button[aria-haspopup="menu"]').click();
      cy.contains('[role="menuitem"]', /^Редактировать$/).click();
      cy.get('[role="dialog"] input[placeholder="Выберите поле"]').type("Статус");
      cy.contains('[data-slot="item"]', /^Статус$/).click();
      cy.get('[role="dialog"] input').last().type("Closed");
      cy.contains('[data-slot="item"]', /^Closed$/).click();
      cy.contains('[role="dialog"] button', "Обновить обращения (20)").click();
      cy.wait("@bulk", {timeout: 60000}).then(({request, response}) => {
        const job = response.body.message.job_id;
        cy.task("rememberBulkJob", job);
        cy.wrap(job).as("bulkJob");
        const selected = request.body.ticket_ids;
        expect(selected).to.have.members(data.names);
        expect([selected[0], selected.at(-1)]).to.have.members(data.refused);
        expect(request.body.data).to.deep.equal({status: "Closed"});
        expect(response.statusCode).to.eq(200);
      });
      cy.contains("Обновлено 18 из 20 тикетов", {timeout: 120000}).should("be.visible");
      cy.get("@result.all").should(calls => {
        const last = calls.at(-1).response.body.message;
        expect(last.state).to.equal("finished");
        expect(last.failed).to.have.members(data.refused);
      });
      cy.task("verifyBulk").should("eq", true);
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.other, pwd: data.password}});
      cy.request("/api/method/helpdesk.api.auth.get_user").its("body.message")
        .should("include", {user_id: data.other, is_agent: true});
      cy.get("@bulkJob").then(job => {
        cy.request({url: "/api/method/helpdesk.api.ticket.bulk_edit_result",
          qs: {job_id: job}, failOnStatusCode: false}).its("status").should("eq", 403);
      });
    });
  });
});
