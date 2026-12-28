describe("Transferred Issue from a virtual Task", () => {
  let data;

  before(() => {
    cy.task("seedVirtualNavigation", null, {log: false}).then(fixture => { data = fixture; });
  });

  beforeEach(() => {
    cy.viewport(1440, 960);
    cy.request({method: "POST", url: "/api/method/login", log: false,
      body: {usr: data.owner, pwd: data.password}});
  });

  function checkTicket() {
    cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/tickets/" + data.ticket);
    cy.get('[data-testid="ticket-plan-workload"]', {timeout: 60000}).should("be.visible");
  }

  function openTaskTree() {
    cy.on("uncaught:exception", error => {
      // Chromium may defer a ResizeObserver notification during chart layout.
      if (error.message.includes("ResizeObserver loop completed with undelivered notifications.")) return false;
    });
    cy.visit("/app/tree/Task?project=" + data.key);
    return cy.get(`.bar-wrapper[data-id="${data.key}"] rect.bar`, {timeout: 90000});
  }

  it("opens the ticket from the virtual Task form", () => {
    cy.visit("/app/task/" + data.key);
    checkTicket();
  });

  it("opens the ticket from the row in the Task list", () => {
    cy.visit("/app/task?project=" + data.key);
    cy.contains(".list-row-container .list-subject a", data.key, {timeout: 90000}).click();
    checkTicket();
  });

  it("opens the ticket from the virtual row in the Task tree", () => {
    openTaskTree();
    cy.contains(".tree-gantt-subject", data.key, {timeout: 90000})
      .find(".tree-gantt-subject-toolbar a.fa-pencil-square-o")
      .should(link => expect(link.attr("href")).to.equal("/app/issue/" + data.key))
      .click({force: true});
    checkTicket();
  });

  it("opens the ticket from the virtual Task bar in Gantt", () => {
    openTaskTree().scrollIntoView().dblclick();
    checkTicket();
  });

  it("opens workload for the same virtual Task from the project Kanban", () => {
    cy.intercept("**/dinext_kanban.api.get_board_summary*").as("boardSummary");
    cy.visit("/app/task/view/kanban/" + encodeURIComponent("Все задачи") + "?project=" + data.key);
    cy.wait("@boardSummary", {requestTimeout: 90000}).its("response.statusCode").should("eq", 200);
    const lane = () => cy.contains("#kanbanapp .swimlane-lane-sticky", "Migration", {timeout: 90000});
    lane().then(header => {
      if (header.attr("aria-expanded") === "false") lane().click();
    });
    lane().should("have.attr", "aria-expanded", "true");
    cy.get(`#kanbanapp article.kanban-card[data-card-name="${data.key}"] .assignments-block`,
      {timeout: 90000}).find(".avatar, .avatar-action").filter(":visible").first().click();
    cy.contains(".modal.show .modal-title", "Workload assignment", {timeout: 90000}).should("be.visible");
    cy.get(`.modal.show [data-fieldname=pwa_rows] .grid-row[data-name="${data.key}"]`).should("be.visible");
  });
});
