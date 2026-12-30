"""Build a fresh Frappe 15 site and verify the two existing HRMS upgrade paths."""
import json
import os
from pathlib import Path
from runpy import run_path
import shutil
from xml.etree import ElementTree
import subprocess
import sys

from helpdesk_snapshot import key


workspace = Path(os.environ["GITHUB_WORKSPACE"])
temporary = Path(os.environ["RUNNER_TEMP"])
work = Path(os.environ.get("HELPDESK_BENCH_WORK", temporary))
bench = work / "helpdesk-bench"
report_dir = temporary / "helpdesk-acceptance"
site = "helpdesk.test"
site_admin_password = "ci-admin"


def run(*args, cwd=None, timeout=1800):
    command = [str(arg) for arg in args]
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, timeout=timeout, check=True)


def fetch(repo, commit, directory):
    run("git", "init", directory)
    run("git", "remote", "add", "origin", f"https://github.com/{repo}.git", cwd=directory)
    run("git", "fetch", "--no-tags", "--depth", "1", "origin", commit, cwd=directory)
    run("git", "checkout", "-b", "dinext-ci-input", "FETCH_HEAD", cwd=directory)
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=directory, text=True).strip()
    if actual != commit:
        raise RuntimeError(f"Expected {repo} at {commit}, got {actual}")
    return directory


def site_command(*args):
    run("bench", "--site", site, *args, cwd=bench)


def helpdesk_tests(group):
    report = report_dir / "helpdesk.xml"
    if group == "all":
        site_command("run-tests", "--app", "helpdesk", "--junit-xml-output", report)
    else:
        run(bench / "env/bin/python", workspace / ".github/ci/helpdesk_test_group.py", site, group, report,
            cwd=bench / "sites")
    return report.name


def hrms_tests(source, pin):
    # HRMS test fixtures follow an ERPNext link to Payment Gateway.
    payments = fetch("frappe/payments", pin, source / "payments")
    run("bench", "get-app", "--skip-assets", "payments", payments, cwd=bench)
    site_command("install-app", "payments")
    run(bench / "env/bin/python", "-m", "pip", "check")
    reports = []
    for doctype, report in (("Leave Application", "leave-application.xml"),
                           ("Leave Ledger Entry", "leave-ledger.xml")):
        site_command("run-tests", "--app", "hrms", "--doctype", doctype,
                     "--junit-xml-output", report_dir / report)
        reports.append(report)
    return reports


def install_original_site(sources, pins):
    sources.mkdir()
    frappe_source = fetch("Dinext-pro/dinext_platform", pins["frappe"], sources / "frappe")
    erpnext_source = fetch("Dinext-pro/dinext_erp", pins["erpnext"], sources / "erpnext")
    hrms_source = fetch("Dinext-pro/hrms", pins["hrms_before"], sources / "hrms")
    run("bench", "init", bench, "--frappe-path", frappe_source,
        "--frappe-branch", "dinext-ci-input", "--skip-assets",
        "--skip-redis-config-generation", "--no-backups", "--python", sys.executable, cwd=work)
    common_config = bench / "sites/common_site_config.json"
    values = json.loads(common_config.read_text())
    values.update(db_host="127.0.0.1", db_port=3306, redis_cache="redis://127.0.0.1:6379/0",
                  redis_queue="redis://127.0.0.1:6379/1", redis_socketio="redis://127.0.0.1:6379/2",
                  mute_emails=True, pause_scheduler=1)
    common_config.write_text(json.dumps(values))
    run("bench", "get-app", "--skip-assets", "erpnext", erpnext_source, cwd=bench)
    run("bench", "get-app", "--skip-assets", "hrms", hrms_source, cwd=bench)
    run("bench", "new-site", site, "--db-host", "127.0.0.1", "--no-mariadb-socket",
        "--mariadb-root-password", "ci", "--admin-password", site_admin_password, "--set-default", cwd=bench)
    site_command("install-app", "erpnext")
    site_command("install-app", "hrms")


def verify_original_version(expected):
    versions = subprocess.check_output(["bench", "version"], cwd=bench, text=True)
    if not any(line.split()[:2] == ["hrms", expected] for line in versions.splitlines()):
        raise RuntimeError(f"Missing starting HRMS version {expected}")


def prepare_or_restore(group, sources, pins, version):
    revisions = {"frappe": pins["frappe"], "erpnext": pins["erpnext"], "hrms": pins["hrms_before"]}
    recipe = {"key": key(workspace), "revisions": revisions, "version": version}
    metadata = work / "legacy-profile.json"
    snapshot = work / "legacy-database.sql.gz"
    if group == "prepare":
        install_original_site(sources, pins)
        verify_original_version(version)
        run("bench", "build", "--apps", "frappe,erpnext", cwd=bench)
        site_command("backup")
        backups = list((bench / "sites" / site / "private/backups").glob("*-database.sql.gz"))
        if len(backups) != 1:
            raise RuntimeError("Expected one clean HRMS database backup")
        backups[0].replace(snapshot)
        metadata.write_text(json.dumps(recipe))
        shutil.rmtree(sources)
        shutil.rmtree("/tmp/ci-package-downloads", ignore_errors=True)
        return
    if json.loads(metadata.read_text()) != recipe:
        raise RuntimeError("The prepared Helpdesk Bench has different upgrade inputs")
    for app, revision in revisions.items():
        actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=bench / "apps" / app, text=True).strip()
        if actual != revision:
            raise RuntimeError(f"The prepared Helpdesk Bench starts at a different {app} revision")
    site_command("restore", snapshot, "--db-root-password", "ci", "--force")
    verify_original_version(version)
    sources.mkdir()


def main():
    group = os.getenv("HELPDESK_COMPATIBILITY_GROUP", "all")
    if group not in {"all", "tickets", "other", "hrms"}:
        raise ValueError(f"Unknown Helpdesk compatibility group: {group}")
    pins = {
        "frappe": os.environ["FRAPPE_SHA"],
        "erpnext": os.environ["ERPNEXT_SHA"],
        "hrms_before": os.environ["HRMS_BEFORE_SHA"],
        "hrms_after": os.environ["HRMS_SHA"],
        "telephony": os.environ["TELEPHONY_SHA"],
        "payments_for_hrms_tests": os.environ["PAYMENTS_SHA"],
    }
    sources = work / "inputs"
    operation = os.getenv("HELPDESK_SNAPSHOT_OPERATION", "")
    version = os.environ["HRMS_BEFORE_VERSION"]
    run("mariadb", "-h", "127.0.0.1", "-uroot", "-pci", "-e",
        "SET GLOBAL character_set_server='utf8mb4'; SET GLOBAL collation_server='utf8mb4_unicode_ci';")
    if operation:
        if (operation not in {"prepare", "restore", "test"} or os.environ.get("CI") != "true"
                or os.environ.get("DINEXT_DEPLOY_ENABLED") != "false"):
            raise RuntimeError("Helpdesk snapshots require disposable CI")
        prepare_or_restore(operation, sources, pins, version)
        if operation in {"prepare", "restore"}:
            return
    else:
        install_original_site(sources, pins)
        verify_original_version(version)
    report_dir.mkdir()

    # Bench may regenerate local Yarn files while installing the starting version.
    # Stage the target checkout separately and leave those changes in the CI snapshot.
    upgraded_hrms = fetch("Dinext-pro/hrms", pins["hrms_after"], sources / "hrms-upgrade")
    hrms_checkout = bench / "apps/hrms"
    shutil.move(hrms_checkout, work / "hrms-before-upgrade")
    shutil.move(upgraded_hrms, hrms_checkout)
    run(bench / "env/bin/python", "-m", "pip", "install", "--no-deps", "-e", hrms_checkout)
    run("yarn", "install", "--check-files", cwd=hrms_checkout)
    site_command("migrate")

    telephony_source = fetch("Dinext-pro/telephony", pins["telephony"], sources / "telephony")
    run("bench", "get-app", "--skip-assets", "telephony", telephony_source, cwd=bench)
    run("bench", "get-app", "--skip-assets", "helpdesk", workspace, cwd=bench)
    run("bench", "setup", "requirements", "--dev", cwd=bench)
    site_command("install-app", "telephony")
    site_command("install-app", "helpdesk")
    site_command("migrate")
    run(bench / "env/bin/python", "-m", "pip", "check")
    if operation == "test":
        run("bench", "build", "--apps", "hrms,telephony,helpdesk", cwd=bench)
    else:
        run("bench", "build", cwd=bench)
    pong = subprocess.check_output(["bench", "--site", site, "execute", "frappe.ping"], cwd=bench, text=True)
    if json.loads(pong) != "pong":
        raise RuntimeError(f"Unexpected ping response: {pong}")

    site_command("set-config", "allow_tests", "True", "--parse")
    reports = [helpdesk_tests(group)]
    if group in {"all", "hrms"}:
        # Use the fixtures created by Frappe's Helpdesk test runner before testing HRMS.
        reports.extend(hrms_tests(sources, pins["payments_for_hrms_tests"]))

    for report in reports:
        cases = ElementTree.parse(report_dir / report).findall(".//testcase")
        if not any(case.find("skipped") is None for case in cases):
            raise RuntimeError(f"No executed tests in {report}")
        if any(case.find("failure") is not None or case.find("error") is not None for case in cases):
            raise RuntimeError(f"Test failures in {report}")

    versions = subprocess.check_output(["bench", "version"], cwd=bench, text=True)
    helpdesk_version = run_path(str(workspace / "helpdesk/__init__.py"))["__version__"]
    for app, expected_version in {"frappe": "15.123.1", "erpnext": "15.123.1",
                                  "hrms": "15.64.6", "telephony": "0.0.1", "helpdesk": helpdesk_version}.items():
        if not any(line.split()[:2] == [app, expected_version] for line in versions.splitlines()):
            raise RuntimeError(f"Missing expected version {app} {expected_version}:\n{versions}")
    (report_dir / "environment.json").write_text(json.dumps({
        "input_shas": pins,
        "helpdesk": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=workspace, text=True).strip(),
        "python": sys.version.split()[0],
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
        "bench_versions": versions,
    }, indent=2) + "\n")
    print(versions, flush=True)


if __name__ == "__main__":
    main()
