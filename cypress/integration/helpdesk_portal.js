describe("Issue portal intake and rollback", () => {
  let data;
  before(() => cy.task("seedPortal", null, {log: false}).then(row => { data = row; }));
  function login(user) {
    cy.request({method: "POST", url: "/api/method/login", log: false,
      body: {usr: user, pwd: data.password}});
  }
  it("creates a customer request once and returns its history to the owner", () => {
    login(data.other);
    cy.request({url: "/api/method/helpdesk.issue_migration.portal.describe",
      qs: {route: "issues"}, failOnStatusCode: false}).its("status").should("eq", 403);
    login(data.owner);
    cy.intercept("POST", "**/helpdesk.issue_migration.portal.submit*").as("submit");
    cy.intercept("**/helpdesk.issue_migration.portal.list_data*").as("listing");
    cy.visit("/issues");
    cy.location("pathname").should("eq", "/helpdesk/my-tickets");
    cy.wait("@listing", {requestTimeout: 60000}).its("response.statusCode").should("eq", 200);
    cy.get('input[name="issue_search"]').type(data.key + "{enter}");
    cy.location("search").should("contain", "issue_search=" + data.key);
    cy.contains(data.key + " · Historical portal request", {timeout: 60000}).click();
    cy.location("pathname").should("eq", "/helpdesk/my-tickets/" + data.ticket);
    cy.contains("Historical portal request", {timeout: 60000}).should("be.visible");
    cy.contains("Type a message").click();
    cy.get('[contenteditable="true"]:visible').first().type("Historical follow-up " + data.key);
    cy.contains("button", "Send").click();
    cy.get(".activity iframe", {timeout: 60000}).should(frames => {
      expect(frames[0].contentDocument.body.innerText).to.include("Historical follow-up " + data.key);
    });
    cy.visit("/support-teaching/new");
    cy.location("pathname").should("eq", "/helpdesk/my-tickets");
    cy.location("search").should("contain", "dinext_form=support-teaching");
    cy.contains(data.key + " · Historical portal request", {timeout: 60000}).should("be.visible");
    cy.get('[data-testid="ticket-create"]').should("not.exist");
    cy.task("setHelpdeskLanguage", {language: "ru"});
    cy.visit("/issues/list");
    cy.get('[data-testid="ticket-create"]', {timeout: 60000}).click();
    cy.location("pathname").should("eq", "/helpdesk/my-tickets/new");
    cy.get('select[name="issue_priority"]', {timeout: 90000}).should("have.value", "Средний").select("Высокий");
    cy.contains(/^Заявка · ЗНО$/).should("be.visible");
    cy.contains("Пожалуйста, введите тему, чтобы продолжить").should("be.visible");
    cy.get('input[maxlength="140"]').first().type(data.key + " portal");
    cy.get('button[aria-label="Прикрепить файл"]').should("be.visible");
    cy.intercept("POST", "**/upload_file*").as("upload");
    cy.intercept({method: "POST", url: "**/upload_file*", times: 1},
      {statusCode: 503, body: {message: "Synthetic file upload failure"}}).as("uploadInterrupted");
    const fileInput = '[data-slot="root"] input[type=file]';
    cy.get(fileInput).first().selectFile({
      contents: Cypress.Buffer.from("Interrupted portal upload"),
      fileName: data.key + "-interrupted.txt",
      mimeType: "text/plain",
    }, {force: true});
    cy.wait("@uploadInterrupted").its("response.statusCode").should("eq", 503);
    cy.contains("Не удалось загрузить файл.").should("be.visible");
    cy.contains(data.key + "-interrupted.txt").should("not.exist");
    cy.get(fileInput).first().selectFile({
      contents: Cypress.Buffer.from("Portal file " + data.key),
      fileName: data.key + "-upload.txt",
      mimeType: "text/plain",
    }, {force: true});
    cy.wait("@upload").then(({response}) => {
      expect(response.statusCode).to.equal(200);
      expect(response.body.message.file_url).to.match(/^\/private\/files\//);
      cy.wrap(response.body.message.file_url).as("fileUrl");
    });
    cy.contains("button", data.key + "-upload.txt").scrollIntoView().should("be.visible");
    cy.contains('[role="status"]', "Добавьте описание к вложениям.").scrollIntoView().should("be.visible");
    cy.contains("button", /^Отправить$/).should("be.disabled");
    cy.get('[contenteditable="true"]:visible', {timeout: 60000}).first().type("Portal body " + data.key);
    cy.contains('[role="status"]', "Добавьте описание к вложениям.").should("not.exist");
    cy.contains("button", /^Отправить$/).should("be.enabled").click();
    cy.wait("@submit").then(({response}) => {
      expect(response.statusCode).to.equal(200);
      const target = response.body.message.name;
      cy.location("pathname").should("eq", "/helpdesk/my-tickets/" + target);
      cy.contains(data.key + " portal", {timeout: 90000}).should("be.visible");
      cy.get(".activity iframe").should(frame => {
        expect(frame[0].contentDocument.body.innerText).to.include("Portal body " + data.key);
      });
      cy.get("@fileUrl").then(url => cy.request(url).its("body").should("equal", "Portal file " + data.key));
      const editMethod = "/api/method/helpdesk.issue_migration.portal_edit.save";
      const readMethod = "/api/method/helpdesk.helpdesk.doctype.hd_ticket.api.get_one";
      const revision = '[data-testid="issue-revision"]';
      const corrected = "Corrected " + data.key;
      const editDescription = () => {
        cy.get('[data-testid="issue-edit"]').click();
        cy.get(revision + ' [contenteditable="true"]').first().type("{selectall}" + corrected);
      };
      cy.intercept("POST", "**/helpdesk.issue_migration.portal_edit.save*").as("edit");
      editDescription();
      cy.request({url:readMethod, qs:{name:target}, log:false}).then(({body}) => {
        cy.window().then(win => {
          cy.request({
            method:"POST", url:editMethod, log:false,
            headers:{"X-Frappe-CSRF-Token":win.csrf_token},
            body:{name:target, previous:body.message.portal_edit.previous, changes:{priority:"Низкий"}},
          }).its("status").should("eq", 200);
        });
      });
      cy.get('[data-testid="issue-save"]').click();
      cy.wait("@edit").its("response.body.exc_type").should("eq", "TimestampMismatchError");
      cy.contains(revision + ' [role="alert"]', "Карточка обращения изменилась. Обновите её перед редактированием.")
        .should("be.visible");
      cy.get(revision + ' [contenteditable="true"]').should("contain.text", corrected);
      cy.request({url:readMethod, qs:{name:target}, log:false}).its("body.message.portal_edit")
        .should(edit => {
          expect(edit.priority).to.eq("Низкий");
          expect(edit.description).to.include("Portal body " + data.key).and.not.include(corrected);
        });

      cy.intercept("**/helpdesk.helpdesk.doctype.hd_ticket.api.get_one*").as("readCurrentRevision");
      cy.contains(revision + " button", /^Отмена$/).click();
      cy.wait("@readCurrentRevision", {requestTimeout:60000}).its("response.statusCode").should("eq", 200);
      editDescription();
      cy.get(revision + " select").should("have.value", "Низкий").select("Высокий");
      cy.get('[data-testid="issue-save"]').click();
      cy.wait("@edit").its("response.statusCode").should("eq", 200);
      cy.get(".activity iframe", {timeout: 60000}).should("have.length", 2).should(frames => {
        expect(frames[0].contentDocument.body.innerText).to.include("Portal body " + data.key);
        expect(frames[1].contentDocument.body.innerText).to.include("Corrected " + data.key);
      });
      cy.contains("Введите сообщение").click();
      cy.get('[contenteditable="true"]:visible').first().type("Follow-up " + data.key);
      cy.contains("button", /^Отправить$/).click();
      cy.get(".activity iframe", {timeout: 90000}).should("have.length", 3).should(frames => {
        expect(frames[2].contentDocument.body.innerText).to.include("Follow-up " + data.key);
      });
      cy.visit("/issues");
      cy.contains(data.key + " portal", {timeout: 60000}).click();
      cy.location("pathname").should("eq", "/helpdesk/my-tickets/" + target);
      cy.contains(data.key + " portal", {timeout: 60000}).should("be.visible");
      cy.task("reversePortal").then(row => {
        expect(row.ticket).to.equal(target);
        expect(row.messages).to.equal(3);
        expect(row.attachments).to.equal(1);
        cy.request({url: "/helpdesk/my-tickets/" + target, followRedirect: false}).then(reply => {
          expect(reply.status).to.equal(302);
          expect(reply.headers.location).to.equal("/issues/" + row.issue);
        });
        cy.visit("/issues/" + row.issue);
        cy.get("body", {timeout: 90000}).should("contain.text", "Corrected " + data.key);
        login(data.other);
        cy.get("@fileUrl").then(url => cy.request({url, failOnStatusCode: false, followRedirect: false})
          .its("status").should("be.oneOf", [403, 404]));
        cy.request({url: "/helpdesk/my-tickets/" + target, followRedirect: false, failOnStatusCode: false})
          .then(reply => expect(reply.headers.location).not.to.equal("/issues/" + row.issue));
      });
    });
  });
});
