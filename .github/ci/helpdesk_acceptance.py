"""Install the pinned Helpdesk stack and run migration acceptance on GitHub Actions."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen


SITE = "localhost"
URL = "http://localhost:8000"
APP = "helpdesk"
APPLICATIONS = Path(__file__).with_name("helpdesk-apps.json")


@contextmanager
def service(bench, log, *arguments):
    with log.open("w") as output:
        process = subprocess.Popen(
            arguments, cwd=bench, stdout=output, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            yield process
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


def wait_for_web(server):
    for _ in range(60):
        if server.poll() is not None:
            raise RuntimeError("Helpdesk test web process exited")
        try:
            with urlopen(f"{URL}/api/method/ping", timeout=2) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError):
            time.sleep(1)
    raise RuntimeError("Helpdesk test site did not reply")


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("This runner creates a site on a disposable GitHub Actions machine")
    source, support = (Path(arg).resolve() for arg in sys.argv[1:3])
    suite = sys.argv[3] if len(sys.argv) > 3 else "full"
    if suite not in ("full", "mail-and-virtual-tasks"):
        raise ValueError("Unknown Helpdesk acceptance suite")
    sys.path.insert(0, str(support))
    import bench_tests

    revisions = json.loads(APPLICATIONS.read_text())
    catalog = {
        name: {"repository": f"https://github.com/Dinext-pro/{repo}.git", "ci_sha": sha}
        for name, pin in revisions.items() if pin is not None
        for repo, sha in (pin,)
    }
    work = Path(os.environ["RUNNER_TEMP"])
    artifacts = work / "helpdesk-acceptance"
    artifacts.mkdir()
    revisions[APP] = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=source, text=True,
    ).strip()
    (artifacts / "revisions.json").write_text(json.dumps(revisions, indent=2) + "\n")
    bench_tests.SITE = SITE
    bench = bench_tests.Bench(work / "dinext-test-bench", work / "dinext-ci-inputs")
    bench.prepare_sources(source, APP, catalog, list(revisions), settings={
        "developer_mode": 1, "host_name": URL, "enable_parallel_workflow_approval": 1,
    })
    bench.run("bench", "validate-dependencies")
    python = str(bench.path / "env/bin/python")
    bench.run(python, "-m", "pip", "check")
    bench.new_site()
    bench.install(revisions)
    bench.finish_setup()
    bench.site("execute", "erpnext.setup.utils.before_tests")
    scripts = bench.path / "apps" / APP / "scripts"
    bench.run(python, scripts / "seed_helpdesk_acceptance.py")
    bench.site("clear-cache")

    if suite == "mail-and-virtual-tasks":
        bench.run(python, scripts / "run_helpdesk_server_tests.py", "--virtual-task", timeout=900)
        return

    bench.run(python, "-m", "pip", "install", "coverage==7.10.7")
    os.environ["COVERAGE_RCFILE"] = str(APPLICATIONS.with_name("helpdesk-coverage.ini"))
    os.environ["COVERAGE_FILE"] = str(work / ".coverage-helpdesk")
    frappe_command = (python, "-m", "coverage", "run", "-m", "frappe.utils.bench_helper", "frappe")
    os.environ["DEV_SERVER"] = "1"
    failed = []
    with ExitStack() as services:
        web = services.enter_context(service(
            bench.path / "sites", artifacts / "web.log",
            *frappe_command, "--site", SITE, "serve", "--port", "8000", "--noreload",
        ))
        services.enter_context(service(
            bench.path / "sites", artifacts / "worker.log", *frappe_command, "worker", "--queue", "short,default,long",
        ))
        services.enter_context(service(
            bench.path, artifacts / "realtime.log", "node", "apps/frappe/socketio.js",
        ))
        wait_for_web(web)
        for suite, arguments, timeout in (
            ("server", ("run_helpdesk_server_tests.py", "--coverage"), 2700),
            ("browser and SMTP", ("run_helpdesk_smtp.py", "--all"), 3000),
        ):
            script, *options = arguments
            try:
                bench.run(python, scripts / script, *options, timeout=timeout)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                failed.append({"suite": suite, "error": str(error)})
    try:
        bench.run(python, "-m", "coverage", "combine")
        bench.run(python, "-m", "coverage", "json", "-o", artifacts / "branch-coverage.json")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        failed.append({"suite": "branch coverage", "error": str(error)})
    if failed:
        (artifacts / "failures.json").write_text(json.dumps(failed, indent=2) + "\n")
        raise RuntimeError("Helpdesk acceptance failed: " + ", ".join(item["suite"] for item in failed))


if __name__ == "__main__":
    main()
