const { execFileSync } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { createServer } = require("node:http");
const path = require("node:path");

const smtpPort = Number(process.env.DINEXT_TEST_SMTP_PORT || 0);
const bulkSpec = "cypress/integration/helpdesk_bulk.js";
const browserGroup = process.env.DINEXT_TEST_HELPDESK_GROUP || "all";
if (!["all", "main", "bulk"].includes(browserGroup)) throw Error("Unknown Helpdesk browser group");
const allSpecs = [
  "cypress/integration/helpdesk_transition.js", "cypress/integration/helpdesk_timesheet.js",
  "cypress/integration/helpdesk_estimates.js", "cypress/integration/helpdesk_issue_details.js",
  "cypress/integration/helpdesk_git.js", "cypress/integration/helpdesk_git_native.js",
  "cypress/integration/helpdesk_workload.js",
  "cypress/integration/helpdesk_virtual_navigation.js", "cypress/integration/helpdesk_native_virtual.js",
  "cypress/integration/helpdesk_direct_virtual.js",
  "cypress/integration/helpdesk_deadlines.js", "cypress/integration/helpdesk_task.js",
  "cypress/integration/helpdesk_split.js", "cypress/integration/helpdesk_internal.js",
  "cypress/integration/helpdesk_conflicts.js", "cypress/integration/helpdesk_cabinet.js",
  "cypress/integration/helpdesk_cabinet_intake.js", "cypress/integration/helpdesk_owner_access.js",
  "cypress/integration/helpdesk_portal.js", "cypress/integration/helpdesk_project_metrics.js",
  bulkSpec, "cypress/integration/helpdesk_localization.js",
  "cypress/integration/helpdesk_feedback_localization.js",
  ...(smtpPort ? ["cypress/integration/helpdesk_smtp.js"] : []),
];
const specs = allSpecs.filter(spec => browserGroup === "all" || (spec === bulkSpec) === (browserGroup === "bulk"));

async function startGitFixture(token) {
  const branches = new Set(["main"]);
  const root = "/api/v4/projects/99/repository/branches";
  const server = createServer((request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    const send = (status, data) => {
      response.writeHead(status, {"Content-Type": "application/json"});
      response.end(JSON.stringify(data));
    };
    if (request.headers["private-token"] !== token) return send(401, {message: "Missing fixture token"});
    if (request.method === "GET" && url.pathname === root) {
      return send(200, [...branches].map(name => ({name})));
    }
    if (request.method === "GET" && url.pathname.startsWith(root + "/")) {
      const name = decodeURIComponent(url.pathname.slice(root.length + 1));
      return branches.has(name) ? send(200, {name}) : send(404, {message: "Unknown branch"});
    }
    if (request.method === "POST" && url.pathname === root) {
      const name = url.searchParams.get("branch");
      if (!/^feature\/HD-TICKET-[0-9]+$/.test(name) || url.searchParams.get("ref") !== "main" || branches.has(name)) {
        return send(400, {message: "Unexpected fixture branch"});
      }
      branches.add(name);
      return send(201, {name, commit: {id: "a".repeat(40)}});
    }
    return send(404, {message: "Unknown fixture route"});
  });
  await new Promise((resolve, reject) => server.once("error", reject).listen(0, "127.0.0.1", resolve));
  return server;
}

module.exports = {
  video: false,
  defaultCommandTimeout: 30000,
  pageLoadTimeout: 180000,
  responseTimeout: 120000,
  taskTimeout: 200000,
  e2e: {
    specPattern: [...specs],
    supportFile: false,
    baseUrl: "http://localhost:8000",
    setupNodeEvents(on, config) {
      if (config.baseUrl !== "http://localhost:8000") throw Error("Unexpected site");
      const scopes = ["portal", "deadlines", "split", "internal", "conflicts", "cabinet", "cabinet_intake", "native_virtual",
        "smtp", "bulk", "git"];
      function invoke(method, ...args) {
        const output = execFileSync("bench", ["--site", "localhost", "execute",
          "helpdesk.issue_migration.browser" + (scopes.includes(method.split(".")[0]) ? "_" : ".") + method,
          "--args", JSON.stringify(args)],
          { cwd: path.resolve(__dirname, "../.."), encoding: "utf8", timeout: 180000 });
        return JSON.parse(output.trim().split("\n").at(-1));
      }
      let current;
      let gitFixture;
      const cleanupFailures = [];
      on("task", {
        async seedNativeGit() {
          const token = randomBytes(20).toString("hex");
          gitFixture = await startGitFixture(token);
          current = {...invoke("git.seed", gitFixture.address().port, randomBytes(20).toString("hex"), token), git: true};
          const {secret, ...fixture} = current;
          return fixture;
        },
        async deliverNativeGitBuild(branch) {
          if (!current?.git || branch !== "feature/HD-TICKET-" + current.native_ticket) {
            throw new Error("Unexpected fixture build");
          }
          const response = await fetch("http://localhost:8000/api/method/dinext_git.api.gitlab_webhooks.receive", {
            method: "POST",
            headers: {"Content-Type": "application/json", "X-Gitlab-Token": current.secret,
              "X-Gitlab-Event": "Pipeline Hook", "X-Gitlab-Event-UUID": current.key + "-pipeline"},
            body: JSON.stringify({object_kind: "pipeline", project: {id: 99, path_with_namespace: current.git_project},
              object_attributes: {id: 42, ref: branch, status: "success", sha: "a".repeat(40),
                url: "https://gitlab.example.invalid/pipelines/42"}}),
            signal: AbortSignal.timeout(30000),
          });
          if (!response.ok) throw new Error("Git fixture delivery failed with HTTP " + response.status);
          return (await response.json()).message.event_log;
        },
        setHelpdeskLanguage({language, peer = false}) {
          return invoke("set_language", current.key, language, Number(peer));
        },
        makeHelpdeskAgent() {
          return invoke("make_agent", current.key);
        },
        grantHelpdeskSettingsRole(role) {
          return invoke("grant_settings_role", current.key, role);
        },
        seedKnowledgeBaseCategories(keepSourceArticle) {
          return invoke("seed_knowledge_base_categories", current.key, Number(Boolean(keepSourceArticle)));
        },
        seedHelpdeskAddressBook() {
          current.addressBook = true;
          return invoke("seed_address_book", current.key);
        },
        seedBulk() {
          current = { ...invoke("bulk.seed"), bulk: true };
          return current;
        },
        rememberBulkJob(job) {
          current.job = job;
          return null;
        },
        verifyBulk() { return invoke("bulk.verify", current.key); },
        seedSmtp() {
          current = { ...invoke("smtp.seed", smtpPort), smtp: true };
          return current;
        },
        sendSmtp() { return invoke("smtp.send", current.key, smtpPort); },
        reverseSmtp(receipt) { return invoke("smtp.reverse", current.key, smtpPort, receipt); },
        seedWithoutHDRole() {
          current = invoke("seed_without_hd_role");
          return current;
        },
        seedCabinetIntake() {
          current = { ...invoke("cabinet_intake.seed"), cabinet_intake: true };
          return current;
        },
        reverseCabinetIntake() { return invoke("cabinet_intake.reverse", current.key); },
        seedCabinet() {
          current = { ...invoke("cabinet.seed"), cabinet: true };
          return current;
        },
        seedProjectMetrics() {
          current = { ...invoke("cabinet.seed_project_metrics"), cabinet: true };
          return current;
        },
        seedProjectHelpdeskTicket(assign) {
          return invoke("cabinet.seed_project_ticket", current.key, assign ? 1 : 0);
        },
        seedChart() {
          current = { ...invoke("cabinet.seed_chart"), cabinet: true };
          return current;
        },
        transferCabinet() { return invoke("cabinet.transfer", current.key); },
        reverseCabinet() { return invoke("cabinet.reverse", current.key); },
        seedConflict() {
          current = { ...invoke("conflicts.seed"), conflicts: true };
          return current;
        },
        editConflict() { return invoke("conflicts.edit", current.key); },
        addConflictMention() { return invoke("conflicts.mention", current.key); },
        conflictMentionStatus(comment) { return invoke("conflicts.mention_status", current.key, comment); },
        addOfflineFileAndAssignment() { return invoke("conflicts.add_offline_file_and_assignment", current.key); },
        addConflictActivity(phase) { return invoke("conflicts.add_activity", current.key, phase); },
        seedInternal() {
          current = { ...invoke("internal.seed"), internal: true };
          return current;
        },
        verifyInternal() { return invoke("internal.verify", current.key); },
        seedSplit() {
          current = { ...invoke("split.seed"), split: true };
          return current;
        },
        reverseSplit() { return invoke("split.reverse", current.key); },
        seedTask() {
          current = invoke("seed_task");
          return current;
        },
        seedDeadlines() {
          current = { ...invoke("deadlines.seed"), deadlines: true };
          return current;
        },
        runDeadlines() { return invoke("deadlines.run", current.key); },
        seedPortal() {
          current = { ...invoke("portal.seed"), portal: true };
          return current;
        },
        reversePortal() { return invoke("portal.reverse", current.key); },
        restoreTransition() { return invoke("restore_transition", current.key); },
        seedEstimates() {
          current = invoke("seed_estimates");
          return current;
        },
        seedIssueDetails() {
          current = invoke("seed_issue_details");
          return current;
        },
        seedWorkload() {
          current = invoke("seed_workload");
          return current;
        },
        seedVirtualNavigation() {
          current = invoke("seed_virtual_navigation");
          return current;
        },
        seedNativeVirtual(direct) {
          current = { ...invoke("native_virtual.seed", direct ? 1 : 0), native_virtual: true };
          return current;
        },
        estimatePlan() { return invoke("estimate_plan", current.key); },
        seedTimesheet() {
          current = invoke("seed_timesheet");
          return current;
        },
        seed() {
          current = invoke("seed", 1);
          return current;
        },
        seedFeedbackTicket() {
          current = invoke("seed_feedback_ticket");
          return current;
        },
        grantFeedbackWrite() { return invoke("grant_feedback_write", current.key); },
        reimportFeedback() { return invoke("reimport_feedback", current.key); },
      });
      on("after:spec", spec => {
        try {
          if (current) {
            const scope = scopes.find(name => current[name]);
            const args = [current.key];
            if (scope === "smtp") args.push(smtpPort);
            if (scope === "bulk" && current.job) args.push(current.job);
            if (scope === "native_virtual" && current.direct) args.push(1, current.native_ticket);
            if (scope === "git") args.push(current.native_ticket);
            try {
              if (current.addressBook) invoke("cleanup_address_book", current.key);
            } finally {
              invoke(scope ? scope + ".cleanup" : "cleanup", ...args);
            }
          }
        } catch (error) {
          cleanupFailures.push(spec.relative);
          console.error("Helpdesk fixture cleanup failed for %s (%s)", spec.relative,
            error?.code ?? error?.status ?? error?.name ?? "unknown error");
        } finally {
          current = null;
          if (gitFixture) {
            gitFixture.close();
            gitFixture = null;
          }
        }
      });
      on("after:run", results => {
        if (cleanupFailures.length) {
          throw new Error("Helpdesk fixture cleanup failed for " + cleanupFailures.join(", "));
        }
        if (!results?.totalTests || results.totalPending || results.totalSkipped) {
          console.error("Helpdesk acceptance counts: tests=%s pending=%s skipped=%s",
            results?.totalTests, results?.totalPending, results?.totalSkipped);
          throw new Error("Helpdesk acceptance did not execute every scenario");
        }
        if (process.env.DINEXT_TEST_HELPDESK_ALL === "1") {
          const executed = new Set(results.runs.filter(run => run.stats.tests > 0).map(run => run.spec.relative));
          const missing = specs.filter(spec => !executed.has(spec));
          if (missing.length) throw new Error("Helpdesk specs missing from the full run: " + missing.join(", "));
        }
      });
    },
  },
};
