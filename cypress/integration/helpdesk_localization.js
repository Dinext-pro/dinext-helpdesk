describe("Helpdesk interface language", () => {
  let data;
  before(() => cy.task("seed", null, {log: false, timeout: 200000}).then(row => { data = row; }));

  function signIn(language, peer = false) {
    cy.clearCookies();
    cy.task("setHelpdeskLanguage", {language, peer});
    cy.request({method: "POST", url: "/api/method/login", log: false,
      body: {usr: peer ? data.other : data.owner, pwd: data.password}});
  }

  function openSettings(label = "Настройки") {
    cy.visit("/helpdesk/tickets/" + data.ticket);
    cy.contains('button[aria-haspopup="menu"]', "Migration", {timeout: 60000}).click();
    cy.contains('[role="menuitem"]', label).click();
    cy.get('[role="dialog"]:visible nav').should("be.visible");
  }

  function dismissHelpPanel() {
    cy.get("body").then(body => {
      const panel = body.find(".fixed:visible").filter((_, element) =>
        /^(Начало работы|Справочный центр)$/.test(element.firstElementChild?.firstElementChild?.textContent.trim() || ""));
      const dismiss = panel.find('button[aria-label="Закрыть"]:visible');
      if (dismiss.length) cy.wrap(dismiss.first()).click();
    });
  }

  it("opens the Russian login page and retains the requested Helpdesk address", () => {
    const searchPath = "/helpdesk/kb-public?from=portal&search=help";
    for (const [path, destination] of [["/helpdesk/", "/helpdesk/home"], [searchPath, searchPath]]) {
      cy.visit(path, {
        onBeforeLoad(window) {
          window.document.cookie = "preferred_language=ru; path=/";
        },
      });
      cy.location("pathname", {timeout: 60000}).should("eq", "/login");
      cy.location("search").should(search => {
        expect(new URLSearchParams(search).get("redirect-to")).to.eq(destination);
      });
      cy.get("html").should("have.attr", "lang", "ru");
      cy.contains('button[type="submit"]:visible', "Логин").should("be.visible");
    }
  });

  it("uses Russian labels in the customer ticket and mobile knowledge base", () => {
    signIn("ru");
    cy.request("/api/method/helpdesk.api.general.get_translations")
      .its("body.message").should(translations => {
        expect(translations["Bulk reply sent successfully to {0} tickets."]).to.include("{0}");
      });
    cy.visit("/helpdesk/my-tickets");
    cy.contains("#app-header header", "Заявки", {timeout: 60000}).should("be.visible");
    cy.visit("/helpdesk/my-tickets/" + data.ticket);
    cy.contains("Сведения об обращении", {timeout: 60000}).should("be.visible");
    cy.contains(data.key).should("be.visible");
    cy.viewport(480, 800);
    cy.intercept({url:"**/helpdesk.api.knowledge_base.get_categories*", times:1},
      {statusCode:403, body:{exc_type:"PermissionError"}}).as("categoryDenied");
    cy.visit("/helpdesk/kb-public");
    cy.get("input[placeholder='Задайте вопрос…']", {timeout: 60000}).should("be.visible");
    cy.wait("@categoryDenied", {requestTimeout:60000}).its("response.statusCode").should("eq", 403);
    cy.contains('[role="alert"]', "Не удалось загрузить категории.").should("be.visible");
    cy.intercept("**/helpdesk.api.knowledge_base.get_categories*").as("categoryList");
    cy.reload();
    cy.wait("@categoryList", {requestTimeout:60000}).its("response.statusCode").should("eq", 200);
    cy.contains('[role="alert"]', "Не удалось загрузить категории.").should("not.exist");
  });

  it("uses the customer's English profile language without changing the ticket", () => {
    signIn("en");
    cy.visit("/helpdesk/my-tickets/" + data.ticket);
    cy.contains("Ticket details", {timeout: 60000}).should("be.visible");
    cy.request("/api/resource/HD%20Ticket/" + data.ticket)
      .its("body.data").should(ticket => {
        expect(ticket.subject).to.eq(data.key);
        expect(ticket.priority).to.eq("High");
      });
  });

  it("localizes the new customer ticket and gates submission on the description", () => {
    signIn("ru");
    cy.viewport(480, 800);
    cy.visit("/helpdesk/my-tickets/new");
    cy.contains("Пожалуйста, введите тему, чтобы продолжить").should("be.visible");
    cy.get('input[placeholder="Краткое описание"]').type("Проверочное обращение");
    cy.get('button[aria-label="Прикрепить файл"]').should("be.visible");
    cy.contains("button", /^Отправить$/).should("be.disabled");
    cy.get('[contenteditable="true"]:visible').first().type("Проверочное описание без отправки");
    cy.contains("button", /^Отправить$/).should("be.enabled");
  });

  it("switches the agent interface to English and back in Preferences", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent", {log: false});
    signIn("ru");
    cy.intercept("POST", "**/helpdesk.api.auth.set_user_preferences*").as("savePreferences");

    function switchLanguage({settings, preferences, hint, save, search, language, heading}) {
      openSettings(settings);
      cy.contains('[role="dialog"]:visible nav button', preferences).click();
      cy.contains('[role="dialog"]:visible span', hint).parent().parent().find("button").click();
      cy.intercept("POST", "**/frappe.desk.search.search_link*", request => {
        if (request.body.doctype === "Language" && request.body.txt === search) {
          request.alias = "findLanguage";
        }
      });
      cy.focused().should("match", 'input[role="combobox"]').type(search, {delay: 0});
      cy.focused().should("have.value", search);
      cy.wait("@findLanguage").then(({response}) => {
        expect(response.statusCode).to.eq(200);
        const option = response.body.message.find(row => row.value === language);
        expect(option).to.exist;
        cy.get('[role="listbox"]:visible').contains('[role="option"]', option.label || option.value).click();
      });
      cy.contains('[role="dialog"]:visible button', new RegExp("^" + save + "$")).click();
      cy.wait("@savePreferences").its("response.statusCode").should("eq", 200);
      cy.contains(new RegExp("^" + heading + "$"), {timeout: 60000}).should("be.visible");
      cy.request("/api/resource/User/" + encodeURIComponent(data.owner))
        .its("body.data.language").should("eq", language);
      cy.getCookie("sid", {log: false}).should("exist").then(({value: previousSession}) => {
        cy.request({method: "POST", url: "/api/method/login", log: false,
          body: {usr: data.owner, pwd: data.password}});
        cy.getCookie("sid", {log: false}).should(cookie => {
          const newSession = cookie?.value;
          expect(Boolean(newSession && newSession !== "Guest" && newSession !== previousSession),
            "fresh authenticated session").to.equal(true);
        });
      });
      cy.visit("/helpdesk/tickets/" + data.ticket);
      cy.contains(new RegExp("^" + heading + "$"), {timeout: 60000}).should("be.visible");
    }

    switchLanguage({
      settings: "Настройки", preferences: "Предпочтения", hint: "Изменить язык приложения.",
      save: "Сохранить", search: "English", language: "en", heading: "Activity",
    });
    switchLanguage({
      settings: "Settings", preferences: "Preferences", hint: "Change language of the application.",
      save: "Save", search: "ru", language: "ru", heading: "Активность",
    });

    cy.request("/api/resource/HD%20Ticket/" + data.ticket)
      .its("body.data").should("include", {subject: data.key, priority: "High"});
  });

  it("uses Russian labels when the same ticket opens in the agent workspace", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent", {log: false});
    signIn("ru");
    cy.visit("/helpdesk/tickets/" + data.ticket);
    cy.contains(data.key, {timeout: 60000}).should("be.visible");
    cy.contains(/^Активность$/, {timeout: 60000}).should("be.visible");
    cy.contains(/^Свернуть$/).should("be.visible");
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message")
      .should(translations => {
        expect(translations["Show {0} when {1} is set to"]).to.include("{0}").and.include("{1}");
        expect(translations["{0} views"]).to.equal("Просмотров — {0}");
      });
    cy.visit("/helpdesk/tickets/new");
    cy.get('input[placeholder="Краткое описание"]', {timeout: 60000}).should("be.visible");
    openSettings();
    cy.contains('[role="dialog"] nav button', /^Агенты$/).should("not.exist");
  });

  it("uses Russian headings and actions across the agent's work pages", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent", {log: false});
    signIn("ru");
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message").then(translations => {
      for (const [path, heading, action] of [
        ["home", "Home"],
        ["tickets", "Tickets", "Create"],
        ["dashboard", "Agent Dashboard"],
        ["customers", "Customers", "Create"],
        ["contacts", "Contacts", "Create"],
        ["kb", "Knowledge Base", "Create"],
      ]) {
        expect(translations[heading], heading).to.match(/[А-Яа-яЁё]/);
        cy.visit("/helpdesk/" + path);
        cy.contains("#app-header header", translations[heading], {timeout: 60000}).should("be.visible");
        if (path === "home") {
          cy.contains("Вы пока не получили отзывов", {timeout: 60000})
            .scrollIntoView().should("be.visible");
        }
        if (action) {
          expect(translations[action], action).to.match(/[А-Яа-яЁё]/);
          cy.contains("#app-header button", translations[action]).should("be.visible");
        }
      }
      cy.visit("/helpdesk/search");
      const placeholder = translations["Search tickets, comments, and communications..."];
      expect(placeholder).to.match(/[А-Яа-яЁё]/);
      cy.get("input[placeholder]", {timeout: 60000}).should(inputs => {
        expect([...inputs].some(input => input.placeholder === placeholder)).to.be.true;
      });
      cy.visit("/helpdesk/tickets/new");
      cy.get('input[placeholder="Краткое описание"]').should("be.visible");
      cy.visit("/helpdesk/locale-check-missing-page");
      expect(translations["Page not found"]).to.match(/[А-Яа-яЁё]/);
      cy.contains(translations["Page not found"]).should("be.visible");
      cy.contains("У вас нет разрешения на просмотр этой страницы, или она больше не существует.")
        .should("be.visible");
      cy.contains('a[href="/helpdesk/tickets"]', "К списку заявок").should("be.visible").click();
      cy.location("pathname").should("eq", "/helpdesk/tickets");
      cy.visit("/helpdesk/call-logs");
      cy.contains("У вас нет доступа к журналу звонков.").should("be.visible");
      cy.contains("#app-header button", "Новая запись о звонке").should("not.exist");
      cy.visit("/helpdesk/tickets?view=STD-VIEW-ALL-FEEDBACK");
      cy.contains("#app-header button", "Мои отзывы").should("be.visible");
      cy.contains(/^Недавно назначенные заявки$/).should("be.visible");
      cy.request("/api/method/helpdesk.api.doc.get_saved_views").its("body.message").should(views => {
        expect(views.find(view => view.name === "STD-VIEW-ALL-FEEDBACK")?.label).to.equal("My Feedback");
      });
    });
  });

  it("localizes empty and filtered dashboard charts and the calendar", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent", {log: false});
    signIn("ru");
    cy.viewport(1440, 1000);
    cy.intercept("POST", "**/helpdesk.api.dashboard.get_dashboard_data*").as("dashboard");
    cy.visit("/helpdesk/dashboard");
    cy.contains("За этот период заявок нет", {timeout: 60000}).scrollIntoView().should("be.visible");
    cy.contains("График появится после создания заявок.").scrollIntoView().should("be.visible");
    cy.get("@dashboard.all").should(requests => {
      expect(requests.some(({request, response}) =>
        request.body?.filters?.agent === data.owner && response?.statusCode === 200
      )).to.eq(true);
    });

    cy.contains("span", /^Последние 30 дней$/).click();
    cy.contains('[role="menuitem"]', /^Последние 7 дней$/).click();
    cy.contains("По выбранным фильтрам заявок нет. Измените период или фильтры.")
      .scrollIntoView().should("be.visible");

    cy.contains("span", /^Последние 7 дней$/).click();
    cy.contains('[role="menuitem"]', /^Пользовательский диапазон$/).click();
    const calendar = '[role="grid"][aria-label="Даты календаря"]';
    const cells = calendar + ' [data-value]:not([data-outside-view])';
    cy.contains(calendar + " div", /^вс$/i).should("be.visible");
    cy.contains("button", /^Сегодня$/).should("be.visible");
    cy.get(cells).should("have.length.at.least", 2).then(days => {
      const [first, last] = [...days].slice(0, 2).map(day => day.getAttribute("data-value"));
      cy.get(calendar + ' [data-value="' + first + '"]').click();
      cy.get(calendar + ' [data-value="' + last + '"]').click();
      const dates = [new Date(first + "T00:00:00Z"), new Date(last + "T00:00:00Z")];
      const format = new Intl.DateTimeFormat("ru", {
        month: "short", day: "numeric", timeZone: "UTC",
        year: dates.some(date => date.getUTCFullYear() !== new Date().getUTCFullYear()) ? "numeric" : undefined,
      });
      cy.contains("span", format.formatRange(...dates).replace(/\s+/g, " ")).should("be.visible");
    });
  });

  it("uses Russian details and notification controls in the mobile agent layout", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent", {log: false});
    signIn("ru");
    cy.viewport(480, 800);
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message").then(translations => {
      for (const key of ["Details", "Source", "Mark all as read"]) {
        expect(translations[key], key).to.match(/[А-Яа-яЁё]/);
      }
      cy.visit("/helpdesk/tickets/" + data.ticket);
      cy.contains('[role="tab"]', translations.Details, {timeout: 60000}).click();
      cy.contains('[role="tabpanel"][data-state="active"]', translations.Source).should("be.visible");
      cy.visit("/helpdesk/notifications");
      cy.contains("#app-header button", translations["Mark all as read"]).should("be.visible");
      cy.contains("button", /^Все категории$/).click();
      cy.contains('[role="menuitem"]', translations.Mentions).click();
      cy.contains("button", translations.Mentions).should("be.visible");
    });
  });

  it("localizes personal settings and saved reply validation for an agent", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent", {log: false});
    signIn("ru");
    openSettings();
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message").then(translations => {
      for (const [tab, detail] of [
        ["Profile", "Manage your profile information."],
        ["Preferences", "Change language of the application."],
        ["Saved Replies", "Manage pre-defined responses that can be used to respond to customer queries."],
        ["Telephony", "Configure your telephony settings."],
      ]) {
        const label = translations[tab];
        expect(label, tab).to.match(/[А-Яа-яЁё]/);
        expect(translations[detail], detail).to.match(/[А-Яа-яЁё]/);
        cy.contains('[role="dialog"]:visible nav button', label).click().should("have.attr", "aria-current", "page");
        cy.contains('[role="dialog"]:visible', translations[detail]).should("be.visible");
      }

      cy.contains('[role="dialog"]:visible nav button', translations["Saved Replies"]).click();
      cy.contains('[role="dialog"]:visible button', translations.New).click();
      cy.contains('[role="dialog"]:visible', translations["New Saved Reply"]).should("be.visible");
      cy.contains('[role="dialog"]:visible', "Заголовок").should("be.visible");
      cy.get('[role="dialog"]:visible [data-placeholder]').should(placeholders => {
        const localized = [...placeholders].map(el => el.getAttribute("data-placeholder"))
          .find(value => value?.startsWith("Здравствуйте"));
        expect(localized).to.include("{{ contact }}").and.include("{{ full_name }}");
      });
      cy.get('[role="dialog"]:visible input[maxlength="50"]').type(data.key);
      cy.contains('[role="dialog"]:visible button', translations.Save).click();
      const validation = translations["Response is required"];
      expect(validation).to.match(/[А-Яа-яЁё]/);
      cy.contains('[role="dialog"]:visible', validation).should("be.visible");
    });
  });

  it("localizes customer and contact records with and without linked data", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent Manager", {log: false});
    cy.task("seedHelpdeskAddressBook").then(addressBook => {
      signIn("ru");
      cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message").then(translations => {
        const label = key => {
          expect(translations[key], key).to.match(/[А-Яа-яЁё]/);
          return translations[key];
        };
        const visit = (section, id) => cy.visit("/helpdesk/" + section + "/" + encodeURIComponent(id));

        visit("customers", addressBook.empty);
        cy.contains(label("No tickets found"), {timeout: 60000}).should("be.visible");
        cy.contains('[role="tab"]', label("Contacts")).click();
        cy.contains(label("No contacts found")).should("be.visible");

        cy.clock(Date.now(), ["setTimeout", "clearTimeout"]).as("chartTimers");
        visit("customers", addressBook.customer);
        cy.get('[data-testid="ticket-stats"] [_echarts_instance_] svg', {timeout: 60000}).should("exist");
        cy.viewport(480, 800);
        cy.get('[data-testid="ticket-stats"]').should("not.exist");
        cy.tick(600);
        cy.get("@chartTimers").then(clock => clock.restore());
        cy.viewport(1440, 960);
        cy.contains('[role="tab"]', label("Contacts"), {timeout: 60000}).click();
        cy.contains(addressBook.email).should("be.visible");
        dismissHelpPanel();
        cy.contains("button", new RegExp("^" + label("Edit") + "$")).click();
        cy.contains('[role="dialog"] h3', label("Edit Customer")).should("be.visible");
        cy.get('[role="dialog"] input').should(inputs => {
          expect([...inputs].some(input => input.value === addressBook.customer)).to.eq(true);
        });

        cy.viewport(480, 800);
        visit("contacts", addressBook.contact);
        cy.contains('[role="tab"]', label("Feedback"), {timeout: 60000}).click();
        cy.contains(label("No feedback yet")).should("be.visible");
        dismissHelpPanel();
        cy.contains("button", new RegExp("^" + label("Edit") + "$")).click();
        cy.contains('[role="dialog"] h3', label("Edit Contact")).should("be.visible");
        cy.get('[role="dialog"] input[type="email"]').should("have.value", addressBook.email);
      });
    });
  });

  it("uses the Russian catalog in the agent manager's settings", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent Manager", {log: false});
    signIn("ru");
    cy.visit("/helpdesk/tickets/" + data.ticket);
    cy.contains("button", /^(Начать|Продолжить)$/, {timeout: 60000}).click();
    cy.contains(/^Справочный центр$/).click();
    cy.get('input[placeholder="Поиск по статьям…"]').should("be.visible")
      .closest(".fixed").find('button[aria-label="Закрыть"]').click();
    openSettings();
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message").then(translations => {
      const dialog = '[role="dialog"]:visible';
      const label = key => {
        expect(translations[key], key).to.match(/[А-Яа-яЁё]/);
        return translations[key];
      };
      const open = key => cy.contains(dialog + " nav button", new RegExp("^" + label(key) + "$"))
        .click().should("have.attr", "aria-current", "page");
      const create = () => cy.contains(dialog + " button", new RegExp("^" + label("New") + "$")).click();

      open("Email Accounts");
      cy.contains(dialog + " h1", label("Email Accounts")).should("be.visible");
      create();
      cy.contains(dialog + " h1", label("Setup Email")).should("be.visible");
      cy.contains(dialog + " p", /^GMail$/).click();
      cy.contains(dialog, "Для настройки GMail включите двухфакторную аутентификацию")
        .should("be.visible");

      open("Email Notifications");
      cy.contains(dialog + " h1", label("Email Notifications")).should("be.visible");
      cy.get(dialog + " button[aria-label]").filter((_, button) =>
        button.getAttribute("aria-label") === label("customize {0}").replace("{0}", label("Acknowledgement"))
      ).should("have.length", 1).click();
      cy.contains(dialog + " label", label("Email Content")).should("be.visible");

      open("Agents");
      cy.contains(dialog + " h1", label("Agents")).should("be.visible");
      cy.contains(dialog + " button", new RegExp("^" + label("Active") + "$")).click();
      cy.contains('[role="menuitem"]', new RegExp("^" + label("All") + "$")).should("be.visible").click();
      cy.get(dialog + " input[placeholder]").filter((_, input) => input.placeholder === label("Search"))
        .type("migration-localization-no-agent");
      cy.contains(dialog, "Измените запрос или фильтры").should("be.visible");

      open("Invite Agents");
      cy.contains(dialog + " label", label("Invite by email")).should("be.visible");
      cy.contains(dialog + " button", label("Send Invites")).should("be.visible");

      open("Teams");
      cy.contains(dialog + " h1", label("Teams")).should("be.visible");
      create();
      cy.contains(dialog + " button", label("New Team")).should("be.visible");
      cy.contains(dialog + " label", label("Members")).should("be.visible");

      open("Business Holidays");
      cy.contains(dialog + " h1", label("Business Holidays")).should("be.visible");
      create();
      cy.contains(dialog + " button", label("New Business Holiday")).should("be.visible");
      cy.contains(dialog + " label", label("From date")).should("be.visible");

      open("Field Dependencies");
      cy.contains('[role="dialog"] nav button', translations["SLA Policies"]).click();
      const policyHeading = translations["Service Level Agreements (SLAs)"];
      expect(policyHeading).to.match(/[А-Яа-яЁё]/);
      cy.contains('[role="dialog"]:visible h1', policyHeading).should("be.visible");
      cy.get('[role="dialog"]:visible').should(dialog => {
        const content = dialog.text();
        expect(content.includes(translations["Policy name"]) || content.includes(translations["No SLA found"])).to.equal(true);
      });
      cy.contains('[role="dialog"] nav button', "ERPNext").click();
      const syncLabel = translations["Enable ERPNext Integration"];
      expect(syncLabel).to.match(/[А-Яа-яЁё]/);
      cy.contains('[role="dialog"]:visible', syncLabel).should("be.visible");

      open("Assignment Rules");
      create();
      cy.contains(dialog + " div", /^Назначать по очереди$/).click();
      cy.contains(/^Назначать по загрузке$/).should("be.visible");
    });
    cy.contains('[role="dialog"] nav button', /^Общие$/).should("not.exist");
  });

  it("localizes article editing, publishing and reading in Russian", () => {
    const title = "Инструкция по тестовому обращению";
    const content = "Откройте карточку и проверьте описание.";
    cy.viewport(1440, 960);
    const readArticle = (name) => cy.request({
      url: "/api/method/helpdesk.api.knowledge_base.get_article",
      qs: {name},
      failOnStatusCode: false,
    });
    const signOut = () => {
      cy.request("/api/method/logout").its("status").should("eq", 200);
      cy.clearCookies();
      cy.getCookie("sid").should("be.null");
    };

    cy.task("grantHelpdeskSettingsRole", "Agent Manager", {log: false});
    signIn("ru");
    cy.intercept("POST", "**/helpdesk.api.knowledge_base.create_category*").as("category");
    cy.visit("/helpdesk/kb");
    cy.contains("#app-header", "База знаний", {timeout: 60000}).should("be.visible");
    dismissHelpPanel();
    cy.contains('[data-testid="ticket-list-header"]', "Заголовок").should("be.visible");
    cy.contains('[data-testid="ticket-list-header"]', "Автор").should("be.visible");
    cy.contains('[data-testid="list-group-header"] span', /^Общие$/)
      .closest('[data-testid="list-group-header"]').find('button[aria-haspopup="menu"]')
      .click();
    cy.contains('[role="menuitem"]', /^Добавить новую статью$/).should("be.visible");
    cy.get("body").type("{esc}");
    cy.contains("#app-header button", /^Создать$/).click();
    cy.contains('[role="menuitem"]', /^Категория$/).click();
    cy.contains('[role="dialog"] button', /^Создать$/).click();
    cy.contains('[role="dialog"] [role="alert"]', "Требуется название").should("be.visible");
    cy.get("@category.all").should("have.length", 0);
    cy.contains('[role="dialog"]', "Создать категорию")
      .find("textarea").type(data.key);
    cy.contains('[role="dialog"] button', /^Создать$/).click();

    cy.wait("@category").its("response.body.message").then(({article, category}) => {
      const agentUrl = "/helpdesk/kb/articles/" + article;
      const customerCategory = "/helpdesk/kb-public/" + category;
      const customerArticle = "/helpdesk/kb-public/articles/" + article;
      cy.location("pathname").should("eq", agentUrl);
      cy.contains("#app-header", "Черновик").should("be.visible");
      cy.get('[placeholder="Заголовок"]').clear().type(title);
      cy.contains("button", /^Сохранить$/).click();
      cy.contains("Тело статьи нельзя оставить пустым.").should("be.visible");
      cy.get('.ProseMirror[contenteditable="true"]').type(content);
      cy.contains("button", /^Сохранить$/).click();
      cy.contains("Статья успешно обновлена.").should("be.visible");
      readArticle(article).its("body.message.status").should("eq", "Draft");
      signOut();
      readArticle(article).its("status").should("eq", 403);

      signIn("ru");
      cy.visit(agentUrl);
      cy.contains("#app-header", "Черновик").should("be.visible");
      dismissHelpPanel();
      cy.contains("#app-header button", /^Опубликовать$/).click();
      cy.contains("Статья опубликована.").should("be.visible");
      cy.contains("#app-header", "Опубликовано").should("be.visible");
      signOut();
      readArticle(article).its("body.message").should("include", {title, status: "Published"});

      signIn("ru", true);
      cy.visit(customerCategory);
      cy.contains("#app-header", "База знаний").should("be.visible");
      cy.contains(title).click();
      cy.location("pathname").should("eq", customerArticle);
      cy.contains(content).should("be.visible");
      cy.contains("Была ли эта статья полезной?").should("be.visible");

      signIn("ru");
      cy.visit(agentUrl);
      cy.contains("#app-header", "Опубликовано").should("be.visible");
      dismissHelpPanel();
      cy.contains("#app-header button", /^Отменить публикацию$/).click();
      cy.contains("Публикация статьи отменена.").should("be.visible");
      cy.contains("#app-header", "Черновик").should("be.visible");
      signIn("ru", true);
      readArticle(article).its("status").should("eq", 403);
      cy.visit(customerArticle);
      cy.location("pathname").should("eq", "/helpdesk/kb-public");
      cy.contains(content).should("not.exist");
      cy.visit(customerArticle + "-missing");
      cy.contains('[role="alert"]', "Не удалось загрузить статью.").should("be.visible");

      signIn("ru");
      cy.intercept("POST", "**/frappe.client.insert*", request => {
        if (request.body?.doc?.doctype === "HD Article") request.alias = "newArticle";
      });
      cy.intercept("**/frappe.onboarding.get_onboarding_status*").as("articleOnboarding");
      cy.visit("/helpdesk/kb");
      cy.wait("@articleOnboarding", {requestTimeout: 60000}).its("response.statusCode").should("eq", 200);
      dismissHelpPanel();
      cy.contains('[data-testid="list-group-header"] span', data.key, {timeout: 60000})
        .closest('[data-testid="list-group-header"]').find('button[aria-haspopup="menu"]').click();
      cy.contains('[role="menuitem"]', /^Добавить новую статью$/).click();
      cy.location("pathname").should("eq", "/helpdesk/articles/new/" + category);
      cy.contains("#app-header", "Новая статья").should("be.visible");
      cy.contains("button", /^Создать$/).click();
      cy.contains('[role="alert"]', "Требуется название").should("be.visible");
      const secondTitle = title + " 2";
      cy.get('textarea[placeholder="Заголовок"]').type(secondTitle);
      cy.contains("button", /^Создать$/).click();
      cy.contains('[role="alert"]', "Введите текст статьи.").should("be.visible");
      cy.get('.ProseMirror[contenteditable="true"]').type(content);
      cy.intercept("**/helpdesk.api.knowledge_base.get_article*").as("readNewArticle");
      cy.contains("button", /^Создать$/).click();
      cy.wait("@newArticle").then(({response}) => {
        expect(response.statusCode).to.eq(200);
        const saved = response.body.message;
        expect(saved).to.include({title: secondTitle, category, status: "Draft"});
        cy.location("pathname").should("eq", "/helpdesk/kb/articles/" + saved.name);
        cy.wait("@readNewArticle", {requestTimeout: 90000}).its("response.body.message")
          .should("include", {name: saved.name, title: secondTitle, status: "Draft"});
        cy.contains("#app-header", "Черновик", {timeout: 60000}).should("be.visible");
        cy.contains(content).should("be.visible");
      });
    });
  });

  it("renames and merges knowledge base categories in Russian", () => {
    cy.task("grantHelpdeskSettingsRole", "Agent Manager", {log: false});
    signIn("ru");
    cy.viewport(1440, 960);
    cy.task("seedKnowledgeBaseCategories", null, {log: false}).then(({source, destination, renamed}) => {
      const label = title => cy.contains('[data-testid="list-group-header"] span', new RegExp("^" + title + "$"),
        {timeout:60000});
      const menu = title => label(title).closest('[data-testid="list-group-header"]')
        .find('button[aria-haspopup="menu"]').click();
      const dialog = '[role="dialog"]:visible';
      cy.intercept("**/frappe.onboarding.get_onboarding_status*").as("categoryOnboarding");
      cy.intercept("POST", "**/frappe.client.set_value*").as("renameCategory");
      cy.intercept("POST", "**/helpdesk.api.knowledge_base.merge_category*").as("mergeCategory");
      cy.visit("/helpdesk/kb");
      cy.wait("@categoryOnboarding", {requestTimeout:60000}).its("response.statusCode").should("eq", 200);
      dismissHelpPanel();

      menu(destination.title);
      cy.contains('[role="menuitem"]', /^Изменить заголовок$/).click();
      const titleInput = () => cy.contains(dialog, "Изменить категорию").find("textarea");
      titleInput().should("have.value", destination.title).focus();
      titleInput().should("be.focused").type("{selectall}" + renamed);
      titleInput().should("have.value", renamed);
      cy.contains(dialog + " button", /^Сохранить$/).click();
      cy.wait("@renameCategory").its("response.body.message")
        .should("include", {name:destination.category, category_name:renamed});
      label(renamed).should("be.visible");

      menu(source.title);
      cy.contains('[role="menuitem"]', /^Объединить$/).click();
      cy.contains(dialog, "Объединить с другой категорией").should("be.visible");
      cy.contains(dialog + " button", /^Объединить$/).click();
      cy.contains(dialog + ' [role="alert"]', "Выберите категорию, в которую нужно объединить статьи.")
        .should("be.visible");
      cy.get("@mergeCategory.all").should("have.length", 0);
      cy.contains(dialog + " button", /^Выберите категорию$/).click();
      cy.focused().should("match", 'input[role="combobox"]').type(renamed, {delay:0});
      cy.contains('[role="option"]', renamed, {timeout:60000}).click();
      cy.contains(dialog + " button", /^Объединить$/).click();
      cy.wait("@mergeCategory").then(({request, response}) => {
        expect(request.body).to.include({source:source.category, target:destination.category});
        expect(response.statusCode).to.eq(200);
      });
      cy.contains("Объединение категорий прошло успешно.").should("be.visible");
      cy.request({url:"/api/method/helpdesk.api.knowledge_base.get_article", qs:{name:source.article}})
        .its("body.message").should("include", {category_id:destination.category, category_name:renamed});
    });
  });

  it("downloads the selected ticket by POST and denies export to a customer", () => {
    const endpoint = "/api/method/frappe.desk.reportview.export_query";
    const filters = JSON.stringify([["name", "=", String(data.ticket)]]);

    cy.task("makeHelpdeskAgent", null, {log: false});
    signIn("ru");
    cy.viewport(1440, 960);
    cy.intercept({pathname:endpoint}).as("ticketDownload");
    cy.visit("/helpdesk/tickets?filters=" + encodeURIComponent(filters));
    cy.contains("[data-testid='ticket-list-header']", "Тема", {timeout:60000}).should("be.visible");
    cy.contains("span", data.key, {timeout:60000}).should("be.visible");
    cy.contains("span", /^Открыт$/).should("be.visible");
    cy.get('[data-testid="ticket-list-header"] input[type="checkbox"]').click();
    cy.contains("Выбрана 1 строка").should("be.visible");
    cy.contains("button", /^Выбрать все$/).should("be.visible");
    cy.contains("button", /^Назначить$/).parent().find('button[aria-haspopup="menu"]').click();
    cy.contains('[role="menuitem"]', /^Экспорт$/).click();
    cy.contains('[role="dialog"]:visible', "Тип экспорта").should("be.visible");
    cy.contains('[role="dialog"]:visible [role="combobox"]', "Excel").click();
    cy.contains('[role="option"]', /^CSV$/).click();
    cy.contains('[role="dialog"]:visible button', /^Скачать$/).click();
    cy.wait("@ticketDownload", {requestTimeout:60000}).then(({request, response}) => {
      expect(request.method).to.eq("POST");
      const values = typeof request.body === "string"
        ? Object.fromEntries(new URLSearchParams(request.body))
        : {...request.body};
      delete values.csrf_token;
      expect(values.doctype).to.eq("HD Ticket");
      expect(values.file_format_type).to.eq("CSV");
      expect(JSON.parse(values.filters)).to.deep.include(["name", "in", [String(data.ticket)]]);
      expect(response.statusCode).to.eq(200);
      expect(String(response.body)).to.include(data.key);

      signIn("ru", true);
      cy.request({url:"/helpdesk/my-tickets", log:false}).then(({body}) => {
        const token = body.match(/window\["csrf_token"\]\s*=\s*"([^"]+)"/)?.[1];
        expect(Boolean(token), "CSRF token for the synthetic customer's session").to.eq(true);
        cy.request({
          method:"POST", url:endpoint, form:true, log:false, failOnStatusCode:false,
          body:{...values, csrf_token:token},
        }).then(result => {
          expect(result.status).to.eq(403);
          expect(String(result.body)).not.to.include(data.key);
        });
      });
    });
  });

  it("moves and deletes an article using Russian controls", () => {
    const dialog = '[role="dialog"]:visible';
    cy.task("grantHelpdeskSettingsRole", "Agent Manager", {log: false});
    signIn("ru");
    cy.viewport(1440, 960);
    cy.task("seedKnowledgeBaseCategories", true, {log: false}).then(({source, destination}) => {
      cy.intercept("POST", "**/helpdesk.api.knowledge_base.move_to_category*").as("articleMove");
      cy.intercept("POST", "**/frappe.client.delete*").as("articleDelete");
      cy.visit("/helpdesk/kb/articles/" + source.article);
      cy.get('textarea[placeholder="Заголовок"]', {timeout:60000}).should("have.value", source.title);
      dismissHelpPanel();
      const actions = () => cy.get('button[aria-label="Другие действия"]');
      actions().click();
      cy.contains('[role="menuitem"]', /^Переместить в$/).click();
      cy.contains(dialog + " button", /^Переместить$/).click();
      cy.contains(dialog + ' [role="alert"]', "Выберите категорию.").should("be.visible");
      cy.get("@articleMove.all").should("have.length", 0);
      cy.contains(dialog + " button", /^Выберите категорию$/).click();
      cy.get('input[role="combobox"]:visible').should("have.length", 1).type(destination.title, {delay:0});
      cy.contains('[role="option"]', destination.title, {timeout:60000}).click();
      cy.contains(dialog + " button", /^Переместить$/).click();
      cy.wait("@articleMove").then(({request, response}) => {
        expect(request.body.category).to.eq(destination.category);
        expect(request.body.articles).to.deep.equal([source.article]);
        expect(response.statusCode).to.eq(200);
      });
      cy.contains("Статья перемещена.").should("be.visible");
      cy.request({
        url:"/api/method/helpdesk.api.knowledge_base.get_article", qs:{name:source.article},
      }).its("body.message.category_id").should("eq", destination.category);

      actions().click();
      cy.contains('[role="menuitem"]', /^Удалить$/).click();
      cy.get("@articleDelete.all").should("have.length", 0);
      cy.contains('[role="menuitem"]', /^Подтвердите удаление$/).click();
      cy.wait("@articleDelete").then(({request, response}) => {
        expect(request.body).to.include({doctype:"HD Article", name:source.article});
        expect(response.statusCode).to.eq(200);
      });
      cy.location("pathname").should("eq", "/helpdesk/kb");
      cy.contains("Статья успешно удалена.").should("be.visible");
      cy.request({
        url:"/api/method/helpdesk.api.knowledge_base.get_article",
        qs:{name:source.article}, failOnStatusCode:false,
      }).its("status").should("eq", 404);
    });
  });

  it("shows the Russian General settings to a system manager", () => {
    cy.task("grantHelpdeskSettingsRole", "System Manager", {log: false});
    signIn("ru");
    openSettings();
    cy.contains('[role="dialog"] nav button', /^Общие$/).click();
    cy.contains('[role="dialog"]', "Значок сайта", {timeout: 60000}).should("be.visible");
    cy.get('[role="dialog"] input[placeholder="Например, 30"]').scrollIntoView().should("be.visible");
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message").then(translations => {
      const heading = translations["Call Logs"];
      const create = translations["New Call Log"];
      const empty = translations["No Call Logs Found"];
      for (const label of [heading, create, empty]) expect(label).to.match(/[А-Яа-яЁё]/);

      cy.intercept("POST", "**/helpdesk.api.doc.get_list_data*").as("callLogs");
      cy.visit("/helpdesk/call-logs");
      cy.contains("#app-header header", heading).should("be.visible");
      cy.wait("@callLogs", {requestTimeout: 60000}).its("response").then(response => {
        expect(response.statusCode).to.equal(200);
        if (response.body.message.total_count === 0) cy.contains(empty).should("be.visible");
      });
      dismissHelpPanel();
      cy.contains("#app-header button", create).click();
      cy.contains('[role="dialog"]', create).should("be.visible");
    });
  });

  it("localizes the Frappe Cloud login confirmation without opening it", () => {
    cy.task("grantHelpdeskSettingsRole", "System Manager", {log: false});
    signIn("ru");
    cy.viewport(1440, 960);
    cy.intercept("**/frappe.integrations.frappe_providers.frappecloud_billing.current_site_info*", {
      message: {
        base_url: "https://frappecloud.com",
        site_name: "helpdesk-test.example.invalid",
        plan: {is_trial_plan: false},
      },
    }).as("cloudSite");
    cy.visit("/helpdesk/tickets/" + data.ticket, {
      onBeforeLoad(window) {
        Object.defineProperty(window, "is_fc_site", {configurable: true, get: () => true, set: () => {}});
        cy.stub(window, "open").as("cloudWindow");
      },
    });
    cy.contains('button[aria-haspopup="menu"]', "Migration", {timeout: 60000}).click();
    cy.contains('[role="menuitem"]', /^Войти в Frappe Cloud$/).click();
    cy.wait("@cloudSite").its("response.statusCode").should("eq", 200);
    cy.contains('[role="dialog"]', "Панель Frappe Cloud откроется в новой вкладке.").should("be.visible");
    cy.contains('[role="dialog"] button', /^Подтвердить$/).should("be.visible");
    cy.get("@cloudWindow").should("not.have.been.called");
  });

  it("shows Russian validation for incomplete telephony settings without saving them", () => {
    cy.task("grantHelpdeskSettingsRole", "System Manager", {log: false});
    signIn("ru");
    cy.intercept(/\/api\/method\/frappe\.client\.get(\?|$)/, request => {
      const body = request.body;
      let doctype = request.query?.doctype || body?.doctype;
      if (!doctype && typeof body === "string") {
        doctype = body.trimStart().startsWith("{")
          ? JSON.parse(body).doctype : new URLSearchParams(body).get("doctype");
      }
      if (doctype === "TP Twilio Settings") {
        request.alias = "twilioSettings";
        request.reply({message: {doctype, name: doctype, enabled: 0, account_sid: "", auth_token: ""}});
      } else if (doctype === "TP Telephony Agent") {
        request.reply({message: {doctype, name: data.owner, default_medium: ""}});
      }
    });
    openSettings();
    cy.request("/api/method/helpdesk.api.general.get_translations").its("body.message").then(translations => {
      cy.contains('[role="dialog"]:visible nav button', translations.Telephony).click();
      cy.wait("@twilioSettings");
      expect(translations.Select).to.match(/[А-Яа-яЁё]/);
      cy.get('[role="dialog"]:visible').contains("button", translations.Select).should("be.visible");
      cy.get('[role="dialog"]:visible').contains(/^Twilio$/).click();
      cy.wait("@twilioSettings").its("response.body.message.enabled").should("eq", 0);
      cy.contains('[role="dialog"]:visible', translations["Configure your Twilio settings for Helpdesk."])
        .should("be.visible");
      cy.intercept("POST", /\/api\/method\/frappe\.client\.(save|set_value)(\?|$)/,
        {statusCode: 409, body: {exception: "Unexpected test write"}}).as("settingsWrite");
      cy.contains('[role="dialog"]:visible label', translations.Enabled).should("be.visible");
      cy.get('[role="dialog"]:visible input[type="checkbox"]').first().check().should("be.checked");
      cy.contains('[role="dialog"]:visible button', translations.Save).click();
      for (const key of ["Account SID is required", "Auth Token is required", "Number is required"]) {
        const message = translations[key];
        expect(message, key).to.match(/[А-Яа-яЁё]/);
        cy.contains('[role="dialog"]:visible', message).should("be.visible");
      }
      cy.get("@settingsWrite.all").should("have.length", 0);
    });
  });
});
