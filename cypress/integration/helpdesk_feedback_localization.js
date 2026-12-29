describe("Customer feedback in Russian", () => {
  it("localizes the feedback form linked from support emails for a guest", () => {
    cy.setCookie("preferred_language", "ru");
    cy.visit("/ticket-feedback/new");
    cy.contains(".web-form-title", "Оцените качество поддержки").should("be.visible");
    cy.contains(".web-form-introduction", "Расскажите, помогли ли мы решить ваш вопрос.").should("be.visible");
    cy.contains('[data-fieldname="feedback_rating"]', "Оценка обратной связи").should("be.visible");
    cy.contains('button[type="submit"]', /^Сохранить$/).should("be.visible");
  });

  it("closes the migrated request with a rating and shows it after reload", () => {
    const comment = "Поддержка помогла решить вопрос.";
    const option = "Instant, top-notch help";
    cy.viewport(1440, 960);
    cy.task("seedFeedbackTicket", null, {log: false}).then(data => {
      const login = user => cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: user, pwd: data.password}});
      const readTicket = (failOnStatusCode = true) => cy.request({
        url: "/api/method/helpdesk.helpdesk.doctype.hd_ticket.api.get_one",
        qs: {name: data.ticket},
        failOnStatusCode,
      });
      const currentUser = () => cy.request("/api/method/frappe.auth.get_logged_user")
        .its("body.message");

      cy.task("setHelpdeskLanguage", {language: "ru"});
      login(data.owner);
      currentUser().should("eq", data.owner);
      cy.intercept("POST", "**/frappe.client.set_value*").as("saveFeedback");
      cy.visit("/helpdesk/my-tickets/" + data.ticket);
      readTicket().its("body.message.can_close").should("eq", false);
      cy.contains("#app-header", data.key).should("be.visible");
      cy.contains("#app-header button", /^Закрыть$/).should("not.exist");
      cy.task("grantFeedbackWrite").should("eq", true);
      cy.reload();
      readTicket().its("body.message.can_close").should("eq", true);
      cy.contains("#app-header button", /^Закрыть$/, {timeout: 60000}).click();
      const dialog = '[role="dialog"]:visible';
      cy.contains(dialog, "Оцените заявку").should("be.visible");
      cy.contains(dialog + " button", /^Отправить оценку$/).should("be.disabled");
      cy.get(dialog + ' [role="radio"][data-index="5"]')
        .should("have.attr", "aria-label", "5 из 5").click();
      cy.contains(dialog + " button", "Помогли сразу и отлично").click();
      cy.contains(dialog + " button", "Помогли сразу и отлично").should("have.attr", "aria-pressed", "true");
      cy.get(dialog + ' textarea[placeholder="Расскажите нам подробнее"]').type(comment);
      cy.intercept({method: "POST", url: "**/frappe.client.set_value*", times: 1},
        {statusCode: 417, body: {exc_type: "ValidationError"}}).as("feedbackRejected");
      cy.contains(dialog + " button", /^Отправить оценку$/).should("be.enabled").click();
      cy.wait("@feedbackRejected").its("response.statusCode").should("eq", 417);
      cy.contains(dialog + ' [role="alert"]', "Не удалось отправить оценку.").should("be.visible");
      readTicket().its("body.message.status").should("eq", "Open");
      cy.contains(dialog + " button", /^Отправить оценку$/).should("be.enabled").click();
      cy.wait("@saveFeedback").then(({request, response}) => {
        expect(response.statusCode).to.eq(200);
        expect(request.body.fieldname).to.deep.eq({
          status: "Closed", feedback: option, feedback_extra: comment,
        });
      });
      readTicket().its("body.message").should("include", {
        status: "Closed", feedback: option, feedback_extra: comment, feedback_rating: 1,
      });
      cy.reload();
      cy.get('[role="img"][aria-label="5 из 5"]').should("be.visible");
      cy.contains("Помогли сразу и отлично").should("be.visible");
      cy.contains(comment).should("be.visible");
      cy.contains("#app-header button", /^Закрыть$/).should("not.exist");

      cy.viewport(480, 800);
      cy.contains('[role="tab"]', /^Детали$/).click();
      cy.get('[role="tabpanel"][data-state="active"]').within(() => {
        cy.get('[role="img"][aria-label="5 из 5"]').should("be.visible");
        cy.contains(comment).should("be.visible");
      });
      cy.visit("/helpdesk/my-tickets");
      cy.location("pathname").should("eq", "/helpdesk/my-tickets");
      cy.task("reimportFeedback").then(({ticket, feedback}) => {
        expect(ticket).not.to.eq(data.ticket);
        expect(feedback).to.deep.eq({feedback: option, feedback_extra: comment, feedback_rating: 1});
        data.ticket = ticket;
        cy.viewport(1440, 960);
        cy.visit("/app/issue/" + data.key);
        cy.location("pathname").should("eq", "/helpdesk/my-tickets/" + ticket);
        readTicket().its("body.message").should(saved => {
          expect(String(saved.name)).to.eq(ticket);
          expect(saved.feedback).to.eq(option);
        });
        cy.get('[role="img"][aria-label="5 из 5"]').should("be.visible");
        cy.contains(comment).should("be.visible");
      });
      cy.session(["feedback peer", data.key], () => {
        login(data.other);
      });
      currentUser().should("eq", data.other);
      cy.then(() => readTicket(false)).then(({status, body}) => {
        expect(status).to.be.oneOf([403, 404]);
        expect(JSON.stringify(body)).not.to.include(comment);
      });
    });
  });
});
