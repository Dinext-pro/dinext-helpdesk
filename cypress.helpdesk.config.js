const { execFileSync } = require("node:child_process");
const path = require("node:path");

const smtpPort = Number(process.env.DINEXT_TEST_SMTP_PORT || 0);
const bulkSpec = "cypress/integration/helpdesk_bulk.js";
const browserGroup = process.env.DINEXT_TEST_HELPDESK_GROUP || "all";
if (!["all", "main", "bulk"].includes(browserGroup)) throw Error("Unknown Helpdesk browser group");
const allSpecs = [
  "cypress/integration/helpdesk_transition.js", "cypress/integration/helpdesk_timesheet.js",
  "cypress/integration/helpdesk_estimates.js", "cypress/integration/helpdesk_issue_details.js",
  "cypress/integration/helpdesk_git.js", "cypress/integration/helpdesk_workload.js",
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
        "smtp", "bulk"];
      function invoke(method, ...args) {
        const output = execFileSync("bench", ["--site", "localhost", "execute",
          "helpdesk.issue_migration.browser" + (scopes.includes(method.split(".")[0]) ? "_" : ".") + method,
          "--args", JSON.stringify(args)],
          { cwd: path.resolve(__dirname, "../.."), encoding: "utf8", timeout: 180000 });
        return JSON.parse(output.trim().split("\n").at(-1));
      }
      let current;
      const cleanupFailures = [];
      on("task", {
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
