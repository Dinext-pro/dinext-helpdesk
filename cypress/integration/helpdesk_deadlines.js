describe("Transferred Replied tickets", () => {
  it("shows the author the result of a single eligible daily closure", () => {
    cy.viewport(1440, 900);
    cy.task("seedDeadlines", null, {log: false}).then(data => {
      cy.request({method: "POST", url: "/api/method/login", log: false,
        body: {usr: data.owner, pwd: data.password}});
      cy.on("window:before:load", (window) => {
        // Exercise the network fallback even when Helpdesk preloads settings.
        Object.defineProperty(window, "hd_config", {
          configurable: true,
          get: () => undefined,
          set: () => {},
        });
      });
      cy.intercept("POST", "**/helpdesk.api.config.get_config*").as("config");
      cy.intercept({method: "POST", url: "**/helpdesk.api.config.get_config*", times: 1},
        {forceNetworkError: true}).as("configInterrupted");
      cy.visit("/app/issue/" + data.key);
      cy.location("pathname", {timeout: 90000}).should("eq", "/helpdesk/my-tickets/" + data.ticket);
      cy.wait("@configInterrupted", {requestTimeout: 60000}).should("have.property", "error");
      cy.wait("@config", {requestTimeout: 60000}).its("response.statusCode").should("eq", 200);
      cy.request("/api/resource/HD%20Ticket/" + data.ticket).its("body.data.status").should("eq", "Replied");
      cy.contains("span", /^Awaiting Response$/, {timeout: 60000}).should("be.visible");
      cy.contains("Type a message").should("be.visible");
      cy.task("runDeadlines").should("eq", true);
      cy.reload();
      cy.wait("@config", {requestTimeout: 60000}).its("response.statusCode").should("eq", 200);
      cy.contains("span", /^Closed$/, {timeout: 60000}).should("be.visible");
      cy.contains("Type a message").should("not.exist");
      cy.request("/api/resource/HD%20Ticket/" + data.ticket).its("body.data.status").should("eq", "Closed");
    });
  });
});
