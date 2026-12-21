"""Build a fresh Frappe 15 site and verify the two existing HRMS upgrade paths."""
import json
import os
from pathlib import Path
from xml.etree import ElementTree
import subprocess
import sys
import time
from urllib.request import urlopen


workspace = Path(os.environ["GITHUB_WORKSPACE"])
temporary = Path(os.environ["RUNNER_TEMP"])
bench = temporary / "helpdesk-bench"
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


def check_customer_localization():
    site_command("compile-po-to-mo", "--app", "helpdesk", "--locale", "ru")
    site_command("clear-cache")
    sid = subprocess.check_output(
        [bench / "env/bin/python", workspace / ".github/ci/seed_customer_localization.py", site],
        cwd=bench / "sites", text=True,
    ).splitlines()[-1]
    env = dict(os.environ, CYPRESS_HELPDESK_SESSION=sid,
               HELPDESK_CYPRESS_REPORT=str(report_dir / "cypress-localization.xml"))
    with (report_dir / "cypress-server.log").open("wb") as log:
        process = subprocess.Popen(["bench", "--site", site, "serve", "--port", "8000", "--noreload"],
                                   cwd=bench, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(45):
                if process.poll() is not None:
                    raise RuntimeError("Helpdesk test server stopped")
                try:
                    with urlopen("http://localhost:8000/api/method/ping", timeout=2) as response:
                        if json.load(response).get("message") == "pong":
                            break
                except OSError:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("Helpdesk test server did not start")
            subprocess.run(["npx", "--yes", "--package=cypress@13.17.0", "cypress", "run",
                            "--project", workspace], env=env, cwd=workspace, timeout=600, check=True)
        finally:
            process.terminate()
            process.wait(timeout=20)
    cases = ElementTree.parse(report_dir / "cypress-localization.xml").findall(".//testcase")
    if len(cases) != 2 or any(
        case.find(status) is not None for case in cases for status in ("failure", "error", "skipped")
    ):
        raise RuntimeError("Both localization tests must pass")


def main():
    report_dir.mkdir()
    pins = {
        "frappe": os.environ["FRAPPE_SHA"],
        "erpnext": os.environ["ERPNEXT_SHA"],
        "hrms_before": os.environ["HRMS_BEFORE_SHA"],
        "hrms_after": os.environ["HRMS_SHA"],
        "telephony": os.environ["TELEPHONY_SHA"],
        "payments_for_hrms_tests": os.environ["PAYMENTS_SHA"],
    }
    sources = temporary / "inputs"
    sources.mkdir()
    frappe_source = fetch("Dinext-pro/dinext_platform", pins["frappe"], sources / "frappe")
    erpnext_source = fetch("Dinext-pro/dinext_erp", pins["erpnext"], sources / "erpnext")
    hrms_source = fetch("Dinext-pro/hrms", pins["hrms_before"], sources / "hrms")
    telephony_source = fetch("Dinext-pro/telephony", pins["telephony"], sources / "telephony")
    run("bench", "init", bench, "--frappe-path", frappe_source,
        "--frappe-branch", "dinext-ci-input", "--skip-assets",
        "--skip-redis-config-generation", "--python", sys.executable, cwd=temporary)
    common_config = bench / "sites/common_site_config.json"
    values = json.loads(common_config.read_text())
    values.update(db_host="127.0.0.1", db_port=3306, redis_cache="redis://127.0.0.1:6379/0",
                  redis_queue="redis://127.0.0.1:6379/1", redis_socketio="redis://127.0.0.1:6379/2",
                  mute_emails=True, pause_scheduler=1)
    common_config.write_text(json.dumps(values))
    run("mariadb", "-h", "127.0.0.1", "-uroot", "-pci", "-e",
        "SET GLOBAL character_set_server='utf8mb4'; SET GLOBAL collation_server='utf8mb4_unicode_ci';")
    run("bench", "get-app", "--skip-assets", "erpnext", erpnext_source, cwd=bench)
    run("bench", "get-app", "--skip-assets", "hrms", hrms_source, cwd=bench)
    run("bench", "new-site", site, "--db-host", "127.0.0.1", "--no-mariadb-socket",
        "--mariadb-root-password", "ci", "--admin-password", site_admin_password, "--set-default", cwd=bench)
    site_command("install-app", "erpnext")
    site_command("install-app", "hrms")

    # Bench may regenerate local Yarn files while installing the starting version.
    # Stage the target checkout separately and leave those changes in the CI snapshot.
    upgraded_hrms = fetch("Dinext-pro/hrms", pins["hrms_after"], sources / "hrms-upgrade")
    hrms_checkout = bench / "apps/hrms"
    hrms_checkout.rename(temporary / "hrms-before-upgrade")
    upgraded_hrms.rename(hrms_checkout)
    run(bench / "env/bin/python", "-m", "pip", "install", "--no-deps", "-e", hrms_checkout)
    run("yarn", "install", "--check-files", cwd=hrms_checkout)
    site_command("migrate")

    run("bench", "get-app", "--skip-assets", "telephony", telephony_source, cwd=bench)
    run("bench", "get-app", "--skip-assets", "helpdesk", workspace, cwd=bench)
    run("bench", "setup", "requirements", "--dev", cwd=bench)
    site_command("install-app", "telephony")
    site_command("install-app", "helpdesk")
    site_command("migrate")
    run(bench / "env/bin/python", "-m", "pip", "check")
    run("bench", "build", cwd=bench)
    pong = subprocess.check_output(["bench", "--site", site, "execute", "frappe.ping"], cwd=bench, text=True)
    if json.loads(pong) != "pong":
        raise RuntimeError(f"Unexpected ping response: {pong}")

    site_command("set-config", "allow_tests", "True", "--parse")
    site_command("run-tests", "--app", "helpdesk", "--junit-xml-output", report_dir / "helpdesk.xml")

    # HRMS test fixtures follow an ERPNext link to Payment Gateway.
    payments_source = fetch("frappe/payments", pins["payments_for_hrms_tests"], sources / "payments")
    run("bench", "get-app", "--skip-assets", "payments", payments_source, cwd=bench)
    site_command("install-app", "payments")
    run(bench / "env/bin/python", "-m", "pip", "check")
    for doctype, report in (("Leave Application", "leave-application.xml"),
                           ("Leave Ledger Entry", "leave-ledger.xml")):
        site_command("run-tests", "--app", "hrms", "--doctype", doctype,
                     "--junit-xml-output", report_dir / report)

    for report in ("helpdesk.xml", "leave-application.xml", "leave-ledger.xml"):
        cases = ElementTree.parse(report_dir / report).findall(".//testcase")
        if not any(case.find("skipped") is None for case in cases):
            raise RuntimeError(f"No executed tests in {report}")
        if any(case.find("failure") is not None or case.find("error") is not None for case in cases):
            raise RuntimeError(f"Test failures in {report}")

    if os.environ.get("RUN_CYPRESS") == "true":
        check_customer_localization()

    versions = subprocess.check_output(["bench", "version"], cwd=bench, text=True)
    for app, expected_version in {"frappe": "15.123.1", "erpnext": "15.123.1",
                                  "hrms": "15.64.6", "telephony": "0.0.1", "helpdesk": "15.2.1"}.items():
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
