describe("Helpdesk interface language", () => {
  let data;
  before(() => cy.task("seed", null, {log: false, timeout: 200000}).then(row => { data = row; }));

  function signIn(language) {
    cy.clearCookies();
    cy.task("setHelpdeskLanguage", language);
    cy.request({method: "POST", url: "/api/method/login", log: false,
      body: {usr: data.owner, pwd: data.password}});
  }

  it("uses Russian labels in the customer ticket and mobile knowledge base", () => {
    signIn("ru");
    cy.request("/api/method/helpdesk.api.general.get_translations")
      .its("body.message").should(translations => {
        expect(translations["Bulk reply sent successfully to {0} tickets."]).to.include("{0}");
      });
    cy.visit("/helpdesk/my-tickets/" + data.ticket);
    cy.contains("Сведения об обращении", {timeout: 60000}).should("be.visible");
    cy.contains(data.key).should("be.visible");
    cy.viewport(480, 800);
    cy.visit("/helpdesk/kb-public");
    cy.get("input[placeholder='Задайте вопрос…']", {timeout: 60000}).should("be.visible");
  });

  it("uses English after switching language without changing the ticket", () => {
    signIn("en");
    cy.visit("/helpdesk/my-tickets/" + data.ticket);
    cy.contains("Ticket details", {timeout: 60000}).should("be.visible");
    cy.request("/api/resource/HD%20Ticket/" + data.ticket)
      .its("body.data").should(ticket => {
        expect(ticket.subject).to.eq(data.key);
        expect(ticket.priority).to.eq("High");
      });
  });

  it("uses Russian labels when the same ticket opens in the agent workspace", () => {
    cy.task("makeHelpdeskAgent", null, {log: false});
    signIn("ru");
    cy.visit("/helpdesk/tickets/" + data.ticket);
    cy.contains(data.key, {timeout: 60000}).should("be.visible");
    cy.contains(/^Активность$/, {timeout: 60000}).should("be.visible");
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message")
      .should(translations => {
        expect(translations["Show {0} when {1} is set to"]).to.include("{0}").and.include("{1}");
        expect(translations["{0} views"]).to.equal("Просмотров — {0}");
      });
  });
});
