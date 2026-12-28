"""Exercise the actual Helpdesk SPA against a disposable Frappe 15 site."""

import json
import os
import subprocess
import time
from urllib.request import urlopen
from xml.etree import ElementTree

from accept_helpdesk import bench, fetch, run, site, site_admin_password, site_command, temporary, work, workspace

URL = "http://127.0.0.1:8173"


def build_site():
    inputs = work / "helpdesk-browser-inputs"
    inputs.mkdir()
    frappe = fetch("Dinext-pro/dinext_platform", os.environ["FRAPPE_SHA"], inputs / "frappe")
    erpnext = fetch("Dinext-pro/dinext_erp", os.environ["ERPNEXT_SHA"], inputs / "erpnext")
    telephony = fetch("Dinext-pro/telephony", os.environ["TELEPHONY_SHA"], inputs / "telephony")
    run("mariadb", "-h", "127.0.0.1", "-uroot", "-pci", "-e",
        "SET GLOBAL character_set_server='utf8mb4'; SET GLOBAL collation_server='utf8mb4_unicode_ci';")
    run("bench", "init", bench, "--frappe-path", frappe, "--frappe-branch", "dinext-ci-input",
        "--skip-assets", "--skip-redis-config-generation", "--no-backups", cwd=work)
    config = bench / "sites/common_site_config.json"
    values = json.loads(config.read_text())
    values.update(db_host="127.0.0.1", redis_cache="redis://127.0.0.1:6379/0",
                  redis_queue="redis://127.0.0.1:6379/1", redis_socketio="redis://127.0.0.1:6379/2",
                  mute_emails=True, pause_scheduler=1)
    config.write_text(json.dumps(values))
    for app, source in (("erpnext", erpnext), ("telephony", telephony), ("helpdesk", workspace)):
        run("bench", "get-app", "--skip-assets", app, source, cwd=bench)
    run("bench", "new-site", site, "--db-host", "127.0.0.1", "--no-mariadb-socket",
        "--mariadb-root-password", "ci", "--admin-password", site_admin_password, "--set-default", cwd=bench)
    for app in ("erpnext", "telephony", "helpdesk"):
        site_command("install-app", app)
    run("bench", "build", cwd=bench)


def wait_for_site(process):
    for _ in range(45):
        if process.poll() is not None:
            raise RuntimeError("Helpdesk test server stopped")
        try:
            with urlopen(URL + "/api/method/ping", timeout=2) as response:
                if json.load(response).get("message") == "pong":
                    return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError("Helpdesk test server did not start")


def run_browser(reports):
    session = subprocess.check_output(
        [bench / "env/bin/python", workspace / ".github/ci/seed_helpdesk_browser.py",
         site, "helpdesk-ci-midnight@example.invalid"], cwd=bench / "sites", text=True,
    ).splitlines()[-1]
    junit = reports / "cypress-sla.xml"
    with (reports / "server.log").open("wb") as log:
        process = subprocess.Popen(["bench", "--site", site, "serve", "--port", "8173", "--noreload"],
                                   cwd=bench, stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_for_site(process)
            subprocess.run(
                ["npx", "--yes", "--package=cypress@13.17.0", "cypress", "run", "--browser", "electron",
                 "--spec", "cypress/e2e/sla-midnight.cy.js", "--config", "baseUrl=" + URL,
                 "--reporter", "junit", "--reporter-options", f"mochaFile={junit},toConsole=true"],
                env={**os.environ, "CYPRESS_HELPDESK_SESSION": session}, cwd=workspace, timeout=600, check=True,
            )
        finally:
            process.terminate()
            process.wait(timeout=20)
    cases = ElementTree.parse(junit).findall(".//testcase")
    if len(cases) != 1 or any(case.find(status) is not None for case in cases for status in ("failure", "error", "skipped")):
        raise RuntimeError("The Helpdesk midnight SLA scenario must pass")


if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("DINEXT_DEPLOY_ENABLED") != "false":
        raise SystemExit("Use the existing localhost Bench for local testing")
    reports = temporary / "helpdesk-sla-browser"
    reports.mkdir()
    build_site()
    run_browser(reports)
