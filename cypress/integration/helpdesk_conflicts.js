describe("Concurrent agent edits", () => {
  it("keeps a stale draft, opens a mention and catches up after reconnecting", () => {
    cy.viewport(1440, 960);
    cy.task("seedConflict", null, {log:false}).then(data => {
      cy.request({method:"POST", url:"/api/method/login", log:false,
        body:{usr:data.owner, pwd:data.password}});
      cy.intercept("POST", "**/frappe.client.set_value*").as("rename");
      cy.visit("/helpdesk/tickets/" + data.ticket);
      cy.contains(".breadcrumbs", data.key, {timeout:90000}).contains(data.key).click();
      const draft = data.key + " draft";
      cy.get('textarea[maxlength="140"]:visible').clear().type(draft);
      cy.task("editConflict").should("eq", true);
      cy.contains("button", /^Rename/).click();
      cy.wait("@rename").then(({response}) => {
        expect(response.body.exc_type).to.eq("TimestampMismatchError");
      });
      cy.get('[data-testid="subject-conflict"]').should("contain", data.key + " concurrent");
      cy.get('textarea[maxlength="140"]:visible').should("have.value", draft);
      cy.contains("button", "Use current subject").click();
      cy.get('textarea[maxlength="140"]:visible').should("have.value", data.key + " concurrent")
        .clear().type(data.key + " final");
      cy.contains("button", /^Rename/).click();
      cy.wait("@rename").its("response.statusCode").should("eq", 200);
      cy.contains(".breadcrumbs", data.key + " final").should("be.visible");
      cy.request("/api/resource/HD%20Ticket/" + data.ticket)
        .its("body.data.subject").should("eq", data.key + " final");

      cy.task("addConflictMention").then(comment => {
        cy.task("conflictMentionStatus", comment).should("deep.equal", [0]);
        cy.intercept("POST", "**/frappe.desk.doctype.notification_log.notification_log.mark_as_read*").as("readMention");
        cy.get("#notifications-btn").click();
        cy.get('.notifications-panel [data-slot="item"][data-state="unread"]')
          .should("have.length", 1).click();
        cy.location("hash").should("eq", "#activity");
        cy.get('[id="comment:' + comment + '"]').should("have.class", "timeline-row-flash")
          .and("contain", data.key + " mention");
        cy.wait("@readMention").its("response.statusCode").should("eq", 200);
        cy.get("#notifications-btn").click();
        cy.get('.notifications-panel [data-slot="item"][data-state="read"]').should("have.length", 1);
        cy.get("#notifications-btn").click();
        cy.task("conflictMentionStatus", comment).should("deep.equal", [1]);
      });

      cy.intercept("**/helpdesk.helpdesk.doctype.hd_ticket.api.get_ticket_assignees*").as("assigneesAfterReconnect");
      cy.window().then(window => {
        const socket = window.document.querySelector("#app").__vue_app__.config.globalProperties.$socket;
        cy.wrap(socket, {log: false}).its("connected").should("eq", true);
        cy.then(() => { socket.disconnect(); });
        cy.task("addOfflineFileAndAssignment").as("offlineAttachment");
        cy.contains(data.key + " offline note").should("not.exist");
        cy.then(() => { socket.connect(); });
        cy.wrap(socket, {log: false}).its("connected").should("eq", true);
      });
      cy.contains(".breadcrumbs", data.key + " after disconnect").should("be.visible");
      cy.contains(data.key + " offline note").should("be.visible");
      cy.wait("@assigneesAfterReconnect", {requestTimeout: 30000}).its("response.body.message")
        .should(items => expect(items.some(item => item.name === data.owner)).to.equal(true));
      cy.get("@offlineAttachment").then(file => {
        cy.contains(file.filename).should("be.visible");
        cy.request(file.url).its("body").should("eq", data.key);
      });
      cy.task("addConflictActivity", "live").should("eq", true);
      cy.contains(data.key + " live note").should("be.visible");
    });
  });
});
