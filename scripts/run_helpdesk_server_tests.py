"""Run the retained Helpdesk migration server acceptance on the local Bench."""

from argparse import ArgumentParser
import os
from pathlib import Path
import subprocess
import sys


PACKAGE = "helpdesk.issue_migration"
SITE = "localhost"
VIRTUAL_TASK_SCENARIOS = (
    "test_intake.run",
    "test_inbound.run",
    "test_imap_transport.run",
    "test_receipts.run",
    "test_direct_virtual_task.run",
    "test_gantt.run",
    "test_git.run",
)
SCENARIOS = (
    "test_site.run",
    "test_discovery.run",
    "test_access.run",
    "test_assignment.run",
    "test_batch.run",
    "test_cabinet.run",
    "test_cabinet_intake.run",
    "test_cabinet_transition.run",
    "test_channels.run",
    "test_channel_http.run",
    "test_conflicts.run",
    "test_customers.run",
    "test_deadlines.run",
    "test_deadlines.run_overdue",
    "test_deadlines.run_historical_dates",
    "test_direct_virtual_task.run",
    "test_estimates.run",
    "test_files.run",
    "test_form_layout.run",
    "test_gantt.run",
    "test_git.run",
    "test_git_http.run",
    "test_http.run",
    "test_http.status_channels",
    "test_imap_transport.run",
    "test_inbound.run",
    "test_intake.run",
    "test_internal.run",
    "test_issue_details.run",
    "test_lifecycle.run",
    "test_feedback.run",
    "test_likes.run",
    "test_localization.run",
    "test_mail_history.run",
    "test_metrics.run",
    "test_native.run",
    "test_native_run.run",
    "test_owner_bridge.run",
    "test_planning.run",
    "test_portal.run",
    "test_portal_list.run",
    "test_private_access.run",
    "test_receipts.run",
    "test_rotation.run",
    "test_runs.run",
    "test_shares.run",
    "test_source_delta.run",
    "test_split.run",
    "test_split_graph.run",
    "test_task_draft.run",
    "test_team_lead.run",
    "test_timesheets.run",
)


def check_site(bench):
    import frappe
    from helpdesk.issue_migration import browser, runner
    from helpdesk.issue_migration.intake import INTAKE

    frappe.init(site=SITE, sites_path=str(bench / "sites"))
    frappe.connect()
    frappe.set_user("Administrator")
    try:
        browser.guard()
        if (not frappe.conf.mute_emails or frappe.conf.get("dinext_issue_writer")
                or frappe.db.count(runner.JOURNAL) or frappe.db.count(INTAKE)):
            raise SystemExit("The suite requires muted email, no writer override and empty migration journals")
    finally:
        frappe.destroy()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List the scenarios without connecting to Frappe")
    parser.add_argument("--virtual-task", action="store_true", help="Run mail, virtual task and Git scenarios")
    parser.add_argument("--coverage", action="store_true", help="Record coverage using the CI coverage configuration")
    args = parser.parse_args()
    scenarios = VIRTUAL_TASK_SCENARIOS if args.virtual_task else SCENARIOS
    if args.list:
        print("\n".join(scenarios))
        return

    project = Path(__file__).resolve().parent.parent
    bench = project.parent.parent
    os.environ["DEV_SERVER"] = "1"
    os.chdir(bench / "sites")
    check_site(bench)
    python = [sys.executable]
    site = ["bench"]
    site_cwd = bench
    if args.coverage:
        os.environ.setdefault("COVERAGE_RCFILE", str(project / ".github/ci/helpdesk-coverage.ini"))
        os.environ.setdefault("COVERAGE_FILE", str(bench / ".coverage-helpdesk"))
        python += ["-m", "coverage", "run"]
        # Bench starts a separate interpreter. Measure the site command inside that interpreter.
        site = [*python, "-m", "frappe.utils.bench_helper", "frappe"]
        site_cwd = bench / "sites"
    failed = []
    if not args.virtual_task:
        result = subprocess.run([*python, "-m", "unittest", f"{PACKAGE}.test_contract"], cwd=project)
        if result.returncode:
            failed.append("test_contract")
    for number, scenario in enumerate(scenarios, 1):
        print(f"[{number}/{len(scenarios)}] {scenario}", flush=True)
        result = subprocess.run([*site, "--site", SITE, "execute", f"{PACKAGE}.{scenario}"], cwd=site_cwd)
        if result.returncode:
            failed.append(scenario)
        check_site(bench)
    if failed:
        raise SystemExit("Failed server scenarios: " + ", ".join(failed))
    suffix = "" if args.virtual_task else " and the mapping contract suite"
    print(f"Passed {len(scenarios)} server scenarios{suffix}")


if __name__ == "__main__":
    main()
