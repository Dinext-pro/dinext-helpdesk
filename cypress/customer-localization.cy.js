describe("Russian customer portal", () => {
  beforeEach(() => {
    const session = Cypress.env("HELPDESK_SESSION");
    expect(Boolean(session), "authenticated Russian customer session").to.equal(true);
    cy.setCookie("sid", session, { log: false });
  });

  it("localizes ticket controls and display values", () => {
    cy.visit("/helpdesk/my-tickets");
    cy.get("html").should("have.attr", "lang", "ru");
    cy.contains("button", "Свернуть").click();
    cy.get('button[aria-label="Развернуть"]').click();
    cy.contains("button", "Свернуть").should("be.visible");
    cy.contains("Обращение о доступе к личному кабинету").should("be.visible");
    cy.contains("button", "Фильтр").should("be.visible");
    cy.get('button[aria-label="Обновить"]').should("be.visible");
    cy.contains("button", /Показать больше|Загрузить ещё/).should("be.visible");
    cy.contains("#app", "Средний").should("be.visible");
    cy.contains("#app", "Закрыт").should("be.visible");
    cy.contains("#app", /несколько секунд|назад|через/).should("be.visible");
  });

  it("localizes the customer knowledge base", () => {
    cy.visit("/helpdesk/kb-public");
    cy.title().should("include", "База знаний");
    cy.get("input").should(($inputs) => {
      expect([...$inputs].map((input) => input.placeholder)).to.include("Задайте вопрос…");
    });
  });
});
