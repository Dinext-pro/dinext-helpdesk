describe("Helpdesk interface language", () => {
  let data;
  before(() => cy.task("seed", null, {log: false, timeout: 200000}).then(row => { data = row; }));

  function signIn(language) {
    cy.clearCookies();
    cy.task("setHelpdeskLanguage", language);
    cy.request({method: "POST", url: "/api/method/login", log: false,
      body: {usr: data.owner, pwd: data.password}});
  }

  function openSettings() {
    cy.visit("/helpdesk/tickets/" + data.ticket);
    cy.contains('button[aria-haspopup="menu"]', "Migration", {timeout: 60000}).click();
    cy.contains('[role="menuitem"]', /^Настройки$/).click();
    cy.get('[role="dialog"]:visible nav').should("be.visible");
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
    cy.task("grantHelpdeskSettingsRole", "Agent", {log: false});
    signIn("ru");
    cy.visit("/helpdesk/tickets/" + data.ticket);
    cy.contains(data.key, {timeout: 60000}).should("be.visible");
    cy.contains(/^Активность$/, {timeout: 60000}).should("be.visible");
    cy.contains(/^Свернуть$/).should("be.visible");
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message")
      .should(translations => {
        expect(translations["Show {0} when {1} is set to"]).to.include("{0}").and.include("{1}");
        expect(translations["{0} views"]).to.equal("Просмотров — {0}");
      });
    cy.visit("/helpdesk/tickets/new");
    cy.get('input[placeholder="Краткое описание"]', {timeout: 60000}).should("be.visible");
    openSettings();
    cy.contains('[role="dialog"] nav button', /^Агенты$/).should("not.exist");
  });

  it("uses the Russian catalog in the agent manager's settings", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent Manager", {log: false});
    signIn("ru");
    cy.visit("/helpdesk/tickets/" + data.ticket);
    cy.contains("button", /^(Начать|Продолжить)$/, {timeout: 60000}).click();
    cy.contains(/^Справочный центр$/).click();
    cy.get('input[placeholder="Поиск по статьям…"]').should("be.visible");
    openSettings();
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message").then(translations => {
      for (const key of ["Email Accounts", "Email Notifications", "Agents", "Invite Agents", "Teams",
        "Business Holidays", "Assignment Rules", "Field Dependencies"]) {
        const label = translations[key];
        expect(label, key).to.match(/[А-Яа-яЁё]/);
        cy.contains('[role="dialog"] nav button', label).click().should("have.attr", "aria-current", "page");
      }
    });
    cy.contains('[role="dialog"] nav button', /^Общие$/).should("not.exist");
  });

  it("shows the Russian General settings to a system manager", () => {
    cy.task("grantHelpdeskSettingsRole", "System Manager", {log: false});
    signIn("ru");
    openSettings();
    cy.contains('[role="dialog"] nav button', /^Общие$/).click();
    cy.contains('[role="dialog"]', "Значок сайта", {timeout: 60000}).should("be.visible");
  });
});
