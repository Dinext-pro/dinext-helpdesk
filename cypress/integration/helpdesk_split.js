describe("Registered ticket split", () => {
  it("moves the selected email once and returns the two threads to separate Issues", () => {
    cy.viewport(1440, 960);
    cy.task("seedSplit", null, {log:false}).then(data => {
      cy.request({method:"POST", url:"/api/method/login", log:false,
        body:{usr:data.owner, pwd:data.password}});
      cy.intercept("POST", "**/helpdesk.helpdesk.doctype.hd_ticket.api.split_ticket*").as("split");
      cy.visit("/app/issue/" + data.key);
      cy.location("pathname", {timeout:90000}).should("eq", "/helpdesk/tickets/" + data.ticket);
      cy.window().then(win => cy.stub(win, "open").as("newTab"));
      cy.get('[data-type="email"]', {timeout:60000}).should("have.length", 2).last()
        .find('button[aria-haspopup="menu"]').last().click();
      cy.contains("Split Ticket").click();
      cy.get('input[placeholder="Add a subject for the new ticket"]').type(data.key + " split");
      cy.contains("button", "Split into new ticket").click();
      cy.wait("@split").then(({request, response}) => {
        expect(response.statusCode).to.eq(200);
        expect(JSON.stringify(request.body)).to.include(data.key + "-reply");
        const child = String(response.body.message);
        expect(child).not.to.equal(String(data.ticket));
        cy.get("@newTab").should("have.been.calledWith", "http://localhost:8000/helpdesk/tickets/" + child, "_blank");
        cy.request({url:"/api/method/frappe.desk.form.activity.get_activity_timeline",
          qs:{doctype:"HD Ticket", name:String(data.ticket)}}).then(({body}) => {
          const mail = body.message.activities.filter(row => row.type === "email");
          expect(mail.map(row => row.data.name)).to.deep.equal([data.key + "-sent"]);
        });
        cy.get('[data-type="email"]', {timeout:60000}).should("have.length", 1)
          .closest(".activity").should("have.attr", "id", "email:" + data.key + "-sent");
        cy.visit("/helpdesk/tickets/" + child);
        cy.contains(data.key + " split", {timeout:60000}).should("be.visible");
        cy.get('[data-type="email"]').should("have.length", 1)
          .closest(".activity").should("have.attr", "id", "email:" + data.key + "-reply");
        cy.task("reverseSplit").then(row => {
          expect(row.ticket).to.eq(child);
          cy.request("/api/resource/Issue/" + row.issue).its("body.data").should("include", {
            subject:data.key + " split", issue_split_from:data.key
          });
        });
      });
    });
  });
});
