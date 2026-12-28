describe("Local internal request", () => {
  it("keeps the original applicant and prevents the owner closing the ticket", () => {
    cy.task("seedInternal", null, {log:false}).then(data => {
      const login = usr => cy.request({method:"POST", url:"/api/method/login", log:false,
        body:{usr, pwd:data.password}});
      const url = "/api/resource/HD%20Ticket/" + data.ticket;
      login(data.other);
      cy.request({url, failOnStatusCode:false}).its("status").should("eq", 403);
      cy.request({url:"/api/method/helpdesk.helpdesk.doctype.hd_ticket.api.get_one",
        qs:{name:data.ticket}, failOnStatusCode:false}).its("status").should("eq", 403);
      login(data.owner);
      cy.request({method:"PUT", url, failOnStatusCode:false, body:{
        status:"Closed", raised_by:data.other, custom_portal_employee:"Fake",
        custom_portal_name:"Fake", custom_portal_department:"Fake"
      }}).then(response => {
        expect([200, 403, 417]).to.include(response.status);
        expect(JSON.stringify(response.body)).not.to.include("CSRF");
      });
      cy.task("verifyInternal").should("eq", true);
      cy.visit("/helpdesk/my-tickets/" + data.ticket);
      cy.get('[data-testid="internal-service"]', {timeout:90000}).should("be.visible")
        .and("contain", data.key + " employee").and("contain", data.key + " division");
      cy.contains("button", /^Close$/).should("not.exist");
    });
  });
});
