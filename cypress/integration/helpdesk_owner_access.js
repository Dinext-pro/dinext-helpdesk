describe("Transferred Issue owned by a user without a Helpdesk role", () => {
  it("opens the owner's ticket, scopes the list and denies write access", () => {
    cy.task("seedWithoutHDRole", null, {log:false}).then(data => {
      cy.request({method:"POST", url:"/api/method/login", log:false, body:{usr:data.owner, pwd:data.password}});
      const api = "/api/resource/HD%20Ticket";
      cy.request({url:api, qs:{filters:JSON.stringify({name:data.ticket})}})
        .its("body.data").should("have.length", 1);
      cy.request({method:"PUT", url:api + "/" + data.ticket,
        body:{subject:"Should not change"}, failOnStatusCode:false}).its("status").should("eq",403);
      cy.visit("/app/issue/" + data.key);
      cy.location("pathname",{timeout:90000}).should("eq","/helpdesk/my-tickets/" + data.ticket);
      cy.contains(data.key,{timeout:90000}).should("be.visible");
      cy.request({method:"POST", url:"/api/method/login", log:false, body:{usr:data.other,pwd:data.password}});
      cy.request({url:api + "/" + data.ticket, failOnStatusCode:false})
        .its("status").should("be.oneOf",[403,404]);
    });
  });
});
