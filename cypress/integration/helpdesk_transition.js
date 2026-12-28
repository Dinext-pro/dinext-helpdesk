describe("Dinext Issue to Helpdesk", () => {
  let data;
  before(() => cy.task("seed", null, {log: false, timeout: 200000}).then(row => { data = row; }));
  function login(user) {
    cy.request({method: "POST", url: "/api/method/login", log: false,
      body: {usr: user, pwd: data.password}});
    cy.request("/api/method/frappe.auth.get_logged_user").its("body.message").should("eq", user);
  }
  it("opens the transferred ticket in the customer's portal", () => {
    login(data.owner);
    cy.request({url: "/api/method/helpdesk.helpdesk.doctype.hd_ticket.api.get_one",
      qs: {name: data.ticket}}).then(response => {
      expect(response.body.message.communications).to.have.length(2);
      expect(JSON.stringify(response.body)).not.to.include("hidden-" + data.owner);
    });
    cy.request("/api/resource/HD%20Ticket/" + data.ticket).its("body.data.subject").should("eq", data.key);
    cy.visit("/helpdesk/my-tickets/" + data.ticket);
    cy.contains(data.key, {timeout: 60000}).should("be.visible");
    for (const [suffix, body] of [["-sent", "Support response"], ["-reply", "Customer follow-up"]]) {
      cy.get("#" + data.key + suffix + " iframe", {timeout: 60000}).scrollIntoView()
        .should("be.visible").should(frame => {
          expect(frame[0].contentDocument.body.innerText).to.include(body + " " + data.key);
        });
    }
  });
  it("denies a different customer the same id and excludes it from lists", () => {
    login(data.other);
    cy.request("POST", "/api/method/helpdesk.issue_migration.runner.destination",
      {key: data.key}).then(response => { expect(response.body.message).not.to.exist; });
    cy.request({url: "/api/resource/HD%20Ticket/" + data.ticket, failOnStatusCode: false})
      .its("status").should("be.oneOf", [403, 404]);
    cy.request({url: "/api/resource/Communication/" + data.key + "-reply", failOnStatusCode: false})
      .its("status").should("be.oneOf", [403, 404]);
    cy.request({method: "POST", url: "/api/method/helpdesk.api.ticket.timesheet_reminder",
      body: {ticket: String(data.ticket)}, failOnStatusCode: false})
      .its("status").should("be.oneOf", [403, 404]);
    cy.request({url: "/api/resource/HD%20Ticket", qs: {filters: JSON.stringify({name: data.ticket})}})
      .its("body.data").should("deep.eq", []);
  });
  it("opens the matching Helpdesk card from the old Desk URL", () => {
    login(data.owner);
    cy.request("POST", "/api/method/helpdesk.issue_migration.runner.destination",
      {key: data.key}).its("body.message").should("eq", "/helpdesk/my-tickets/" + data.ticket);
    cy.visit("/app/issue/" + data.key);
    cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/my-tickets/" + data.ticket);
    cy.contains(data.key).should("be.visible");
  });
  it("loads the styled Dinext desktop in a fresh session", () => {
    const failures = [];
    cy.intercept({resourceType: "stylesheet"}, req => {
      req.on("response", res => {
        if (res.statusCode >= 400) failures.push(req.url);
      });
    });
    login(data.owner);
    cy.visit("/app/dinext");
    cy.get(".navbar", {timeout: 90000}).should("be.visible").and("have.css", "display", "flex");
    cy.document().should(doc => {
      const links = [...doc.querySelectorAll('link[rel="stylesheet"]')];
      expect(links.length).to.be.greaterThan(0);
      const unloaded = links.filter(link => !link.sheet).map(link => ({
        href: link.href,
        media: link.media,
        disabled: link.disabled,
      }));
      expect(failures, "stylesheet requests with HTTP errors").to.deep.eq([]);
      expect(unloaded, "stylesheets not applied to the desktop").to.deep.eq([]);
    });
  });
  it("routes the Issue list selection through the same map", () => {
    login(data.owner);
    // Enter the list directly, without interrupting a pending workspace render.
    cy.visit("/app/issue/view/list");
    cy.window().its("frappe.boot.user", {timeout: 90000}).should("exist");
    cy.get('.list-row a[href*="/issue/' + data.key + '"]', {timeout: 90000}).first().click();
    cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/my-tickets/" + data.ticket);
    cy.contains(data.key, {timeout: 60000}).should("be.visible");
  });
  it("uses the same no-store destination from customer and teaching bookmarks", () => {
    login(data.owner);
    for (const prefix of ["/issues/", "/support-teaching/"]) {
      cy.request({url: prefix + data.key + "/edit", followRedirect: false}).then(response => {
        expect(response.status).to.equal(302);
        expect(response.headers.location).to.equal("/helpdesk/my-tickets/" + data.ticket);
        expect(response.headers["cache-control"]).to.contain("no-store");
      });
    }
  });
  it("opens the original form after reversing the transfer", () => {
    cy.task("restoreTransition");
    login(data.owner);
    cy.visit("/app/issue/" + data.key);
    cy.window().its("cur_frm.doc.name", {timeout: 60000}).should("eq", data.key);
    cy.location("pathname").should("eq", "/app/issue/" + data.key);
  });
});
