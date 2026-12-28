describe("Assigned customer requests created in Helpdesk", () => {
  it("opens the new ticket directly and the resulting Issue after rollback", () => {
    const card = '[data-portal-widget="cabinet-deadlines"]';
    cy.viewport(1440, 960);
    cy.task("seedCabinetIntake", null, {log:false}).then(data => {
      const subject = data.key + " portal";
      const target = "/helpdesk/my-tickets/" + data.fresh;
      function openCabinet() {
        cy.visit("/app/my-cabinet");
        cy.get(card, {timeout:90000}).should("contain.text", subject)
          .and("not.contain.text", data.key + " independent");
        cy.request({url:"/api/method/dinext_common.dinext_dashboard.api.get_dashboard",
          qs:{workspace:"My Cabinet"}}).its("body.message.widgets").then(widgets => {
          const summary = widgets.find(item => item.id === "cabinet-deadlines").data;
          expect(summary.counts).to.deep.equal({overdue:0, today:1, upcoming:0});
          expect(summary.items.map(row => row.label)).to.deep.equal([subject]);
        });
      }
      cy.request({method:"POST", url:"/api/method/login", log:false, body:{usr:data.owner, pwd:data.password}});
      openCabinet();
      cy.contains(card + " a", subject).should("have.attr", "href", target).click();
      cy.location("pathname", {timeout:90000}).should("eq", target);
      cy.contains(subject, {timeout:90000}).should("be.visible");
      cy.task("reverseCabinetIntake").then(({issue}) => {
        openCabinet();
        cy.contains(card + " button", subject).click();
        cy.location("pathname", {timeout:90000}).should("eq", "/app/issue/" + issue);
        cy.window().its("cur_frm.doc.subject", {timeout:60000}).should("eq", subject);
      });
    });
  });
});
