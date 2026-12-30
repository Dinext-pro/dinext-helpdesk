describe("Helpdesk in User Timesheet", () => {
  let data;
  before(() => cy.task("seedTimesheet", null, {log: false}).then(row => { data = row; }));
  it("offers a migrated Issue, copies the previous period once and follows the stable key", () => {
    cy.request({method:"POST", url:"/api/method/login", log:false,
      body:{usr:data.owner, pwd:data.password}});
    cy.intercept("**/dinext_timesheets.dinext_timesheets.user_timesheet.api.copy_positions_from_previous_timesheet*").as("copy");
    cy.visit("/app/user-timesheet/" + data.sheet);
    cy.get(".user-timesheet-table", {timeout:120000}).should("exist");
    cy.window().should(win => {
      const tree = win.cur_frm?.ut?.tasksData;
      expect(tree).to.be.an("array");
      const items = tree.flatMap(group => Object.values(group).flat()).flatMap(group => group.tasks_issues);
      expect(items.filter(item => item.name === data.key && item.tsdoctype === "Issue")).to.have.length(1);
    });
    for (let i=0; i<2; i++) {
      cy.contains(".inner-group-button", "Positions from Previous Timesheet").find('button[data-toggle="dropdown"]').click();
      cy.contains(".inner-group-button .dropdown-item", "Positions from Previous Timesheet").click();
      cy.wait("@copy").its("response.statusCode").should("eq", 200);
      cy.window().should(win => {
        const rows = win.cur_frm.ts_positions.filter(p => p.document_type === "Issue" && p.document_name === data.key);
        expect(rows).to.have.length(1);
      });
    }
    cy.visit("/app/issue/" + data.key);
    cy.location("pathname", {timeout:90000}).should("eq", "/helpdesk/my-tickets/" + data.ticket);
    cy.contains(data.key, {timeout:90000}).should("be.visible");
    cy.contains("button", "Remind Me Later").click();
    cy.window().should(win => {
      const until = Number(win.localStorage.getItem(`${win.location.host}:${data.owner}:timesheet-overdue-until`));
      expect(until - Date.now()).to.be.within(29 * 60000, 30 * 60000 + 1000);
    });
    cy.reload();
    cy.contains(data.key, {timeout:90000}).should("be.visible");
    cy.contains("Remind Me Later").should("not.exist");
    cy.window().then(win => win.localStorage.setItem(`${win.location.host}:${data.owner}:timesheet-overdue-until`, "1"));
    cy.reload();
    cy.contains("button", "Go to Timesheets").click();
    cy.location("pathname").should("include", "/app/user-timesheet");
    cy.window({timeout:90000}).should(win => {
      expect(win.cur_list?.doctype).to.eq("User Timesheet");
      expect(win.cur_list.data.map(row => row.name)).to.deep.eq([data.key + "-prev"]);
    });
    cy.get(".list-row-container:visible", {timeout:90000}).should("have.length", 1);
  });
});
