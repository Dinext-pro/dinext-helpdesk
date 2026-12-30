"""T47/T48 on localhost: create a branch, deliver webhooks and reconcile over HTTP."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from secrets import token_hex
from threading import Thread
from urllib.parse import parse_qs, unquote, urlsplit

import frappe
import requests
from frappe.utils.password import remove_encrypted_password, set_encrypted_password

from . import browser, runner


class GitLabFixture(HTTPServer):
    def __init__(self, project_id, token, branch_token, pipeline):
        super().__init__(("127.0.0.1", 0), GitLabResponse)
        self.project_id = project_id
        self.token = token
        self.branch_token = branch_token
        self.pipeline = pipeline
        self.paused = True
        self.requests = []
        self.created = []


class GitLabResponse(BaseHTTPRequestHandler):
    def do_GET(self):
        fixture = self.server
        path = urlsplit(self.path).path.removeprefix(f"/api/v4/projects/{fixture.project_id}/")
        fixture.requests.append(path)
        pipeline = fixture.pipeline
        token = self.headers.get("PRIVATE-TOKEN")
        if path.startswith("repository/branches/"):
            if token != fixture.branch_token:
                return self.respond(401, {"message": "Missing branch token"})
            branch = unquote(path.removeprefix("repository/branches/"))
            if branch not in ("main", *fixture.created):
                return self.respond(404, {"message": "No such branch"})
            return self.respond(200, {"name": branch})
        responses = {
            "merge_requests": [],
            "pipelines": [{"id": pipeline["id"]}],
            f"pipelines/{pipeline['id']}": pipeline,
            f"pipelines/{pipeline['id']}/jobs": [],
            "releases": [],
            "repository/branches": [{"name": pipeline["ref"]}],
        }
        if token != fixture.token:
            return self.respond(401, {"message": "Missing test token"})
        if path == "pipelines" and fixture.paused:
            return self.respond(503, {"message": "Fixture paused"})
        if path not in responses:
            return self.respond(404, {"message": "Unknown fixture route"})
        self.respond(200, responses[path])

    def do_POST(self):
        fixture = self.server
        request = urlsplit(self.path)
        if request.path != f"/api/v4/projects/{fixture.project_id}/repository/branches":
            return self.respond(404, {"message": "Unknown fixture route"})
        if self.headers.get("PRIVATE-TOKEN") != fixture.branch_token:
            return self.respond(401, {"message": "Missing branch token"})
        params = parse_qs(request.query)
        branch = fixture.pipeline["ref"]
        if params != {"branch": [branch], "ref": ["main"]} or branch in fixture.created:
            return self.respond(400, {"message": "Unexpected branch request"})
        fixture.created.append(branch)
        self.respond(201, {"name": branch, "commit": {"id": fixture.pipeline["sha"]}})

    def respond(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def deliver(http, secret, project, pipeline, status, delivery):
    response = http.post(
        "http://localhost:8000/api/method/dinext_git.api.gitlab_webhooks.receive",
        headers={"X-Gitlab-Event": "Pipeline Hook", "X-Gitlab-Event-UUID": delivery,
                 "X-Gitlab-Token": secret},
        json={"object_kind": "pipeline", "project": project,
              "object_attributes": {**pipeline, "url": pipeline["web_url"], "status": status}},
        timeout=30, allow_redirects=False,
    )
    assert response.status_code == 200, ("Webhook status", response.status_code)
    result = response.json()["message"]
    assert result["ok"]
    return result["event_log"]


def cleanup(key, owner, instance, mapping):
    frappe.db.rollback()
    pair = frappe.db.get_value(runner.JOURNAL, key, ["active", "ticket_id"], as_dict=True)
    if pair:
        if pair.active:
            runner.reverse_delta(key)
        runner.rollback(key)
    artifacts = frappe.get_all("Development Artifact", filters={"gitlab_instance": instance}, pluck="name")
    if artifacts:
        frappe.db.delete("Development Artifact Link", {"artifact": ["in", artifacts]})
        frappe.db.delete("Development Artifact", {"name": ["in", artifacts], "gitlab_instance": instance})
    frappe.db.delete("GitLab Event Log", {"gitlab_instance": instance})
    frappe.db.delete("Reconciliation Cursor", {"project_mapping": mapping})
    frappe.db.delete("GitLab Project Mapping", {"name": mapping, "parent": key})
    for field in ("api_token", "webhook_secret"):
        remove_encrypted_password("GitLab Instance", instance, field)
    frappe.db.delete("GitLab Instance", {"name": instance})
    remove_encrypted_password("User", owner, "custom_gitlab_branch_api_token")
    if frappe.db.exists("Issue", {"name": key, "project": key}):
        browser.cleanup(key)
    frappe.db.commit()


def run():
    from .git import create
    from dinext_git.services.gitlab.projector import collect_work_item_summary
    from dinext_git.services.gitlab.reconcile import reconcile_mapping

    browser.guard()
    assert not frappe.conf.get("dinext_issue_writer"), "Expected a localhost outside cutover"
    assert not frappe.db.exists("Development Workflow Rule", {"target_doctype": "Issue",
                                                               "enabled": 1, "project": ["is", "not set"]})
    data = browser.seed()
    key, owner, ticket = data["key"], data["owner"], data["ticket"]
    browser.make_agent(key)
    frappe.get_doc(doctype="Custom DocPerm", parent="Issue", parenttype="DocType",
                   parentfield="permissions", role="Migration " + key,
                   read=1, write=1, if_owner=1, permlevel=0).db_insert()
    frappe.clear_cache(doctype="Issue")
    instance = key + "-git"
    mapping = key + "-mapping"
    secret, token, branch_token = token_hex(16), token_hex(16), token_hex(16)
    project = {"id": 99, "path_with_namespace": "migration/" + key.lower()}
    pipeline = {"id": 42, "iid": 1, "ref": "bugfix/" + key, "sha": "a" * 40, "status": "success",
                "web_url": "https://gitlab.example.invalid/pipelines/42"}
    with GitLabFixture(project["id"], token, branch_token, pipeline) as gitlab, requests.Session() as http:
        thread = Thread(target=gitlab.serve_forever, daemon=True)
        thread.start()
        http.trust_env = False
        try:
            frappe.get_doc(doctype="GitLab Instance", name=instance,
                           base_url=f"http://127.0.0.1:{gitlab.server_port}",
                           enabled=1, verify_ssl=1, timeout_seconds=6).db_insert()
            set_encrypted_password("GitLab Instance", instance, token, "api_token")
            set_encrypted_password("GitLab Instance", instance, secret, "webhook_secret")
            # Exercise the named reconciliation explicitly, without the scheduled poller.
            frappe.get_doc(doctype="GitLab Project Mapping", name=mapping, parent=key, parenttype="Project",
                           parentfield="custom_git_project_mappings", gitlab_instance=instance, project=key,
                           gitlab_group_path="migration", gitlab_project_path=project["path_with_namespace"],
                           gitlab_project_id=str(project["id"]), enabled=0).db_insert()
            frappe.db.commit()

            latest = deliver(http, secret, project, pipeline, "success", key + "-latest")
            assert deliver(http, secret, project, pipeline, "success", key + "-latest") == latest
            assert deliver(http, secret, project, pipeline, "running", key + "-earlier") != latest
            frappe.db.rollback()  # Read the webhook requests' committed state in a fresh transaction.
            assert frappe.db.count("GitLab Event Log", {"gitlab_instance": instance}) == 2
            filters = {"gitlab_instance": instance, "artifact_type": "pipeline", "external_id": "42"}
            artifact = frappe.db.get_value("Development Artifact", filters)
            assert artifact and frappe.db.count("Development Artifact", filters) == 1

            cursor = {"project_mapping": mapping, "artifact_type": "pipeline"}
            try:
                reconcile_mapping(mapping)
            except frappe.ValidationError as error:
                assert "503" in str(error), str(error)
            else:
                raise AssertionError("Expected the reconciliation service to be paused")
            assert frappe.db.get_value("Reconciliation Cursor", cursor, "status") == "failed"
            assert not frappe.db.get_value("GitLab Project Mapping", mapping, "last_reconciled_pipeline_at")
            gitlab.paused = False
            assert reconcile_mapping(mapping)["pipelines"] == 1
            assert frappe.db.get_value("Reconciliation Cursor", cursor, "status") == "idle"
            assert frappe.db.get_value("Development Artifact", artifact, "artifact_status") == "success"
            assert collect_work_item_summary("Issue", key)["last_pipeline_status"] == "success"
            assert not frappe.db.get_value("Issue", key, "custom_git_last_pipeline_status")

            # The mapping stays disabled for the scheduler in every committed transaction.
            frappe.db.set_value("GitLab Project Mapping", mapping, "enabled", 1)
            set_encrypted_password("User", owner, branch_token, "custom_gitlab_branch_api_token")
            try:
                frappe.set_user(owner)
                branch = create("HD Ticket", ticket, mapping, "bugfix/{key}", "main")
            finally:
                frappe.set_user("Administrator")
            assert gitlab.created == [pipeline["ref"]] and branch["branch_name"] == pipeline["ref"]
            assert frappe.db.exists("Development Artifact Link", {
                "artifact": branch["artifact"], "target_doctype": "Issue", "target_name": key,
            })

            runner.reverse_delta(key)
            runner.rollback(key)
            assert not frappe.db.exists("HD Ticket", ticket)
            assert frappe.db.get_value("Issue", key, "custom_git_last_pipeline_status") == "success"
            assert frappe.get_all("Development Artifact Link", filters={"artifact": artifact},
                                  fields=["target_doctype", "target_name", "extracted_key"]) == [
                {"target_doctype": "Issue", "target_name": key, "extracted_key": key}
            ]
            assert gitlab.requests.count("pipelines") == 2
        finally:
            gitlab.shutdown()
            thread.join()
            cleanup(key, owner, instance, mapping)
    return True
