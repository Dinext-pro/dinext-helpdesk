describe("Personal deadlines through the Helpdesk transition", () => {
  const card = '[data-portal-widget="cabinet-deadlines"]';
  const statuses = '.modal.show .frappe-control[data-fieldname="provider_statuses"]';
  const workspace = "/app/my-cabinet";

  function edit() {
    cy.get('#page-Workspaces .dinext-dashboard:visible').should("not.have.attr", "aria-busy");
    const group = "#page-Workspaces .inner-group-button:has(.dx-dashboard-menu):visible";
    cy.get(`${group} .dx-dashboard-menu`).click({scrollBehavior: false});
    cy.contains(`${group} .dropdown-menu.show .dropdown-item`, "Customize for Me").click({scrollBehavior: false});
    cy.get(".dx-toolbar:visible", {timeout:60000}).should("be.visible");
    cy.get('[data-widget-id="cabinet-deadlines"]:visible .dx-controls button[aria-label="Edit"]').click();
    cy.get(statuses).should("be.visible");
  }

  function save() {
    cy.contains(".modal.show button.btn-primary", "Apply").click();
    cy.contains(".dx-toolbar button", "Save").click();
    cy.get(".dx-toolbar").should("not.exist");
    cy.reload();
  }

  it("retains status filters, counts, order, dates and the working link across cutover and rollback", () => {
    cy.viewport(1440, 960);
    cy.task("seedCabinet", null, {log:false}).then(data => {
      const key = data.key;
      function check(subject, filtered) {
        const labels = [key + " today", key + " " + subject];
        if (!filtered) labels.unshift(key + " late");
        cy.get(card, {timeout:90000}).should("contain.text", labels[0])
          .and("contain.text", key + " " + subject).and("not.contain.text", key + " mirror")
          .and("not.contain.text", key + " closed");
        if (filtered) cy.get(card).should("not.contain.text", key + " late");
        cy.request({url:"/api/method/dinext_common.dinext_dashboard.api.get_dashboard",
          qs:{workspace:"My Cabinet"}}).its("body.message.widgets").then(widgets => {
          const summary = widgets.find(item => item.id === "cabinet-deadlines").data;
          expect(summary.counts).to.deep.equal({overdue:filtered ? 0 : 1, today:1, upcoming:1});
          expect(summary.items.map(row => row.label)).to.deep.equal(labels);
          expect(summary.items.map(row => row.due)).to.deep.equal(data.dates.slice(filtered ? 1 : 0));
          expect(summary.items.at(-1)).to.include({name:key, doctype:"Issue"});
        });
      }
      cy.request({method:"POST", url:"/api/method/login", log:false, body:{usr:data.owner, pwd:data.password}});
      cy.visit(workspace);
      check("request", false);
      cy.contains(card + " button", key + " request").click();
      cy.location("pathname", {timeout:90000}).should("eq", "/app/issue/" + key);
      cy.visit(workspace);
      cy.get(card, {timeout:90000}).should("be.visible");
      edit();
      for (const status of ["Working", "Replied"]) {
        cy.get(statuses).find("input:visible").clear().type(status);
        cy.get(statuses).contains(".awesomplete ul:visible li", status).should("be.visible");
        cy.get(statuses).find("input:visible").type("{enter}");
        cy.get(statuses).find(".tb-selected-value").contains(status).should("be.visible");
      }
      save();
      check("request", true);
      cy.task("transferCabinet").then(({ticket}) => {
        cy.reload();
        check("updated", true);
        cy.contains(card + " button", key + " updated").click();
        cy.location("pathname", {timeout:90000}).should("eq", "/helpdesk/my-tickets/" + ticket);
        cy.contains(key + " updated", {timeout:90000}).should("be.visible");
      });
      cy.task("reverseCabinet").should("eq", key + " updated");
      cy.visit(workspace);
      check("updated", true);
      edit();
      cy.get(statuses).find(".tb-selected-value").should("have.length", 2);
      for (let i = 0; i < 2; i++) cy.get(statuses).find(".btn-remove").first().click();
      save();
      check("updated", false);
      cy.contains(card + " button", key + " updated").click();
      cy.location("pathname", {timeout:90000}).should("eq", "/app/issue/" + key);
      cy.window().its("cur_frm.doc.subject", {timeout:60000}).should("eq", key + " updated");
    });
  });
});
