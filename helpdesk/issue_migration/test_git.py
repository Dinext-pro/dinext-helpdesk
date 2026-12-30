"""Check the Git API without contacting any Git server."""
from unittest.mock import patch

import frappe

from . import runner
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    from dinext_git.api import development_panel as native_panel
    from dinext_git.services.gitlab import branch_actions as native_service
    from . import git as panel
    branches = panel
    flags = {key: frappe.flags.get(key) for key in ("in_test", "initial_sync", "mute_emails")}
    writer = frappe.conf.get("dinext_issue_writer")

    def denied(ticket):
        try:
            panel.work_item_identity("HD Ticket", ticket)
        except frappe.PermissionError:
            return
        raise AssertionError("Unexpected Git access")

    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        key = seed()
        ticket = runner.apply(key)
        with patch("helpdesk.utils.is_agent", return_value=True):
            denied(ticket)
            runner.activate(key)
            with patch.object(native_panel, "get_mappings_for_project", return_value=[]):
                denied(ticket)
            with patch.object(native_panel, "get_mappings_for_project", return_value=["synthetic"]), \
                    patch.object(native_panel, "_should_show_gitlab_tab", return_value=True):
                for call, method in ((branches.preview, "preview_branch"), (branches.create, "create_branch"),
                                      (branches.options, "get_branch_dialog_options")):
                    with patch.object(native_service, method) as mock:
                        call("HD Ticket", ticket)
                        mock.assert_called_once()
                        assert mock.call_args.args[:2] == ("Issue", key)
                with patch.object(native_panel, "get_panel", return_value={"can_create_branch": True}) as payload:
                    assert panel.get_panel("Issue", key) == {"show_gitlab_tab": False}
                    payload.assert_not_called()
                    panel.get_panel("HD Ticket", ticket)
                    payload.assert_called_once_with("Issue", key)
                    frappe.conf.dinext_issue_writer = "freeze"
                    assert not panel.get_panel("HD Ticket", ticket)["can_create_branch"]
                    with patch.object(native_service, "create_branch") as remote:
                        for doctype, name in (("HD Ticket", ticket), ("Issue", key)):
                            try:
                                branches.create(doctype, name)
                            except frappe.ValidationError:
                                pass
                            else:
                                raise AssertionError("Created a branch while the request was frozen")
                        remote.assert_not_called()
                    frappe.conf.dinext_issue_writer = writer
                with patch.object(panel, "work_item_identity", return_value=("Issue", key)), \
                        patch.object(native_panel, "get_panel", return_value={"can_create_branch": True}) as payload, \
                        patch.object(frappe, "has_permission", return_value=False):
                    assert not panel.get_panel("HD Ticket", ticket)["can_create_branch"]
                    payload.assert_called_once_with("Issue", key)
                with patch("helpdesk.utils.is_agent", return_value=False):
                    denied(ticket)
                    try:
                        panel.work_item_identity("Issue", key)
                    except frappe.PermissionError:
                        pass
                    else:
                        raise AssertionError("Legacy alias bypassed the active ticket")
            from dinext_git.services.gitlab.projector import update_work_item_summary
            before = frappe.get_doc("Issue", key).as_dict()
            summary = update_work_item_summary("Issue", key)
            assert before == frappe.get_doc("Issue", key).as_dict()
            assert "custom_git_artifact_count" in runner.reverse_delta(key)
            runner.rollback(key)
            assert frappe.db.get_value("Issue", key, "custom_git_artifact_count") == summary["artifact_count"]
        branch_round_trip()
        native_branch_round_trip()
        freeze_projection_round_trip()
    finally:
        frappe.conf.dinext_issue_writer = writer
        frappe.flags.update(flags)
        frappe.db.rollback()
    return True


def freeze_projection_round_trip():
    from dinext_git.services.gitlab.projector import update_work_item_summary
    from .git import DEFERRED, drain_deferred

    writer = frappe.conf.get("dinext_issue_writer")
    keys = [seed(), seed()]
    try:
        frappe.conf.dinext_issue_writer = "freeze"
        for key in keys:
            before = frappe.get_doc("Issue", key).as_dict()
            frappe.get_doc(doctype="Development Artifact", name=key, artifact_type="pipeline",
                           artifact_status="success", artifact_name=key).db_insert()
            frappe.get_doc(doctype="Development Artifact Link", name=key, artifact=key,
                           target_doctype="Issue", target_name=key).db_insert()
            for _ in range(2):
                assert update_work_item_summary("Issue", key)["artifact_count"] == 1
            assert frappe.get_doc("Issue", key).as_dict() == before
            assert frappe.db.count(DEFERRED, {"issue": key}) == 1
        assert drain_deferred() == 0

        migrated, legacy = keys
        runner.apply(migrated)
        runner.move_links(migrated)
        runner.activate(migrated)
        assert not frappe.db.exists(DEFERRED, migrated)
        assert frappe.parse_json(frappe.db.get_value(runner.JOURNAL, migrated, "assignment_state"))["git_dirty"]
        assert not frappe.db.get_value("Issue", migrated, "custom_git_artifact_count")
        runner.reverse_delta(migrated)
        runner.rollback(migrated)
        assert frappe.db.get_value("Issue", migrated, "custom_git_artifact_count") == 1
        frappe.db.set_value("Development Artifact", migrated, "artifact_status", "failed")
        assert update_work_item_summary("Issue", migrated)["last_pipeline_status"] == "failed"
        assert frappe.db.get_value("Issue", migrated, "custom_git_last_pipeline_status") == "success"

        frappe.conf.dinext_issue_writer = "issue"
        assert drain_deferred() == 2
        assert drain_deferred() == 0
        assert not frappe.db.exists(DEFERRED, migrated) and not frappe.db.exists(DEFERRED, legacy)
        assert frappe.db.get_value("Issue", migrated, "custom_git_last_pipeline_status") == "failed"
        assert frappe.db.get_value("Issue", legacy, "custom_git_artifact_count") == 1
    finally:
        frappe.conf.dinext_issue_writer = writer


def branch_round_trip():
    from . import git as development_panel, git as gitlab_branches
    from dinext_git.services.gitlab import branch_actions as service
    from dinext_git.tests.test_utils import make_gitlab_instance, make_mapping, make_project

    key = seed()
    project = make_project()
    frappe.db.set_value("Issue", key, "project", project, update_modified=False)
    instance = make_gitlab_instance()
    mapping = make_mapping(project, instance)
    ticket = runner.apply(key)
    runner.activate(key)
    expected = "bugfix/" + key
    with patch.object(service, "_get_user_gitlab_branch_token", return_value="synthetic"), \
            patch.object(service, "GitLabClient") as mock_client:
        client = mock_client.return_value
        client.get_project.return_value = {"id": 99}
        client.list_branches.return_value = [{"name": "develop"}, {"name": "main"}]
        client.get_branch.side_effect = lambda project, name: {"name": name} if name == "main" else None
        client.create_branch.return_value = {"name": expected, "commit": {"id": "synthetic"}}
        assert development_panel.get_panel("HD Ticket", ticket)["can_create_branch"]
        assert "main" in gitlab_branches.options("HD Ticket", ticket, mapping)["available_base_branches"]
        assert gitlab_branches.preview("HD Ticket", ticket, mapping, "bugfix/{key}", "main")["branch_name"] == expected
        result = gitlab_branches.create("HD Ticket", ticket, mapping, "bugfix/{key}", "main")
        assert result["branch_name"] == expected
        client.create_branch.assert_called_once()
        project_id, branch_name, base_branch = client.create_branch.call_args.args
        assert (str(project_id), branch_name, base_branch) == ("99", expected, "main")
        assert frappe.db.exists("Development Artifact Link", {
            "artifact": result["artifact"], "target_doctype": "Issue", "target_name": key, "extracted_key": key,
        })
        panel = development_panel.get_panel("HD Ticket", ticket)
        assert panel["summary"]["artifact_count"] == 1
        assert panel["grouped_artifacts"][mapping]["artifacts_by_type"]["branch"][0]["artifact_name"] == expected
    assert not frappe.db.get_value("Issue", key, "custom_git_artifact_count")
    writer = frappe.conf.get("dinext_issue_writer")
    try:
        frappe.conf.dinext_issue_writer = "freeze"
        pipeline = reconcile_pipeline_round_trip(instance, mapping, key, expected)
        assert not frappe.db.get_value("Issue", key, "custom_git_artifact_count")
    finally:
        frappe.conf.dinext_issue_writer = writer
    assert development_panel.get_panel("HD Ticket", ticket)["summary"]["last_pipeline_status"] == "success"
    runner.reverse_delta(key)
    runner.rollback(key)
    assert frappe.db.get_value("Issue", key, ["custom_git_artifact_count", "custom_git_last_pipeline_status"]) == (
        2, "success",
    )
    assert frappe.db.exists("Development Artifact Link", {
        "artifact": pipeline, "target_doctype": "Issue", "target_name": key, "extracted_key": key,
    })


def native_branch_round_trip():
    from . import git as panel, project as project_context
    from .virtual_task import PROJECT_FIELD, TASK_FIELD
    from dinext_git.services.gitlab import branch_actions as service
    from dinext_git.services.gitlab.helpdesk import ticket_key
    from dinext_git.services.gitlab.normalizer import normalize_pipeline_event
    from dinext_git.tests.test_utils import make_gitlab_instance, make_key_alias, make_mapping, make_project

    project = make_project()
    instance = make_gitlab_instance()
    mapping = make_mapping(project, instance)
    other_project = make_project()
    other_mapping = make_mapping(other_project, instance)
    ticket = frappe.get_doc(doctype="HD Ticket", subject="New Git request", status="Open", status_category="Open",
                           ticket_type="Incident", priority="Medium", raised_by="fixture@example.invalid",
                           **{PROJECT_FIELD: project})
    ticket.generate_key()
    ticket.db_insert()
    name = str(ticket.name)
    key = ticket_key(name)
    branch = "bugfix/" + key
    assert not ticket.get(TASK_FIELD)
    assert project_context.context(ticket)["git"]

    with patch.object(service, "_get_user_gitlab_branch_token", return_value="synthetic"), \
            patch.object(service, "GitLabClient") as remote:
        client = remote.return_value
        client.get_project.return_value = {"id": 99}
        client.list_branches.return_value = [{"name": "main"}]
        client.get_branch.side_effect = lambda project_id, ref: {"name": ref} if ref == "main" else None
        client.create_branch.return_value = {"name": branch, "commit": {"id": "synthetic"}}
        assert panel.options("HD Ticket", name, mapping)["available_base_branches"] == ["develop", "main"]
        assert panel.preview("HD Ticket", name, mapping, "bugfix/{key}", "main")["branch_name"] == branch
        with patch("helpdesk.utils.is_agent", return_value=False):
            try:
                panel.get_panel("HD Ticket", name)
            except frappe.PermissionError:
                pass
            else:
                raise AssertionError("A customer received the Git summary")
        frappe.db.savepoint("native_git_collision")
        try:
            legacy = seed()
            make_key_alias("Issue", legacy, key, alias_type="Dinext Key", project=project)
            try:
                panel.create("HD Ticket", name, mapping, "bugfix/{key}", "main")
            except frappe.ValidationError as error:
                assert key in str(error)
            else:
                raise AssertionError("A colliding legacy alias was used for a new ticket")
            client.create_branch.assert_not_called()
        finally:
            frappe.db.rollback(save_point="native_git_collision")
        result = panel.create("HD Ticket", name, mapping, "bugfix/{key}", "main")
        client.create_branch.assert_called_once()
    assert frappe.db.exists("Development Artifact Link", {
        "artifact": result["artifact"], "target_doctype": "HD Ticket", "target_name": name, "extracted_key": key,
    })
    pipeline = reconcile_pipeline_round_trip(instance, mapping, key, branch, doctype="HD Ticket", name=name)
    assert panel.get_panel("HD Ticket", name)["summary"]["last_pipeline_status"] == "success"
    crossed = normalize_pipeline_event(instance, other_mapping, {
        "object_attributes": {"id": 43, "ref": branch, "status": "success", "sha": "b" * 40},
    })["pipeline"]
    assert pipeline != crossed
    assert not frappe.db.exists("Development Artifact Link", {"artifact": crossed})


def reconcile_pipeline_round_trip(instance, mapping, key, branch, *, doctype="Issue", name=None):
    from dinext_git.api import gitlab_webhooks
    from dinext_git.services.gitlab import reconcile

    secret = frappe.get_doc("GitLab Instance", instance).get_password("webhook_secret")
    project_path = frappe.db.get_value("GitLab Project Mapping", mapping, "gitlab_project_path")
    pipeline_id = 42
    url = "https://gitlab.example.com/pipelines/42"
    attributes = {"id": pipeline_id, "iid": 1, "ref": branch, "sha": "a" * 40, "url": url}

    def deliver(status, delivery_id):
        payload = {
            "project": {"id": 99, "path_with_namespace": project_path},
            "object_attributes": {**attributes, "status": status},
        }
        headers = {
            "X-Gitlab-Event": "Pipeline Hook",
            "X-Gitlab-Event-UUID": delivery_id,
            "X-Gitlab-Token": secret,
        }
        with patch.object(gitlab_webhooks, "read_webhook_payload", return_value=payload), \
                patch.object(frappe, "get_request_header", side_effect=headers.get):
            result = gitlab_webhooks.receive()
        assert result["ok"]
        return result["event_log"]

    latest = deliver("success", "latest")
    assert deliver("success", "latest") == latest
    deliver("running", "earlier")
    filters = {"gitlab_instance": instance, "artifact_type": "pipeline", "external_id": str(pipeline_id)}
    pipeline = frappe.db.get_value("Development Artifact", filters)
    assert pipeline
    with patch.object(reconcile, "GitLabClient") as mock_client:
        client = mock_client.return_value
        client.get_project.return_value = {"id": 99}
        client.list_merge_requests.return_value = []
        client.list_releases.return_value = []
        client.list_branches.return_value = [{"name": branch}]
        client.list_pipelines.side_effect = [ConnectionError("synthetic interruption"), [{"id": pipeline_id}]]
        client.get_pipeline.return_value = {**attributes, "status": "success", "web_url": url}
        client.get_pipeline_jobs.return_value = []
        try:
            reconcile.reconcile_mapping(mapping)
        except ConnectionError:
            pass
        else:
            raise AssertionError("Expected interrupted GitLab reconciliation")
        cursor = {"project_mapping": mapping, "artifact_type": "pipeline"}
        assert frappe.db.get_value("Reconciliation Cursor", cursor, "status") == "failed"
        assert not frappe.db.get_value("GitLab Project Mapping", mapping, "last_reconciled_pipeline_at")
        assert reconcile.reconcile_mapping(mapping)["pipelines"] == 1
    assert frappe.db.get_value("Reconciliation Cursor", cursor, "status") == "idle"
    assert frappe.db.get_all("Development Artifact", filters=filters, pluck="name") == [pipeline]
    assert frappe.db.get_value("Development Artifact", pipeline, "artifact_status") == "success"
    assert frappe.db.get_all("Development Artifact Link", filters={"artifact": pipeline},
                             fields=["target_doctype", "target_name", "extracted_key"]) == [
        {"target_doctype": doctype, "target_name": name or key, "extracted_key": key},
    ]
    return pipeline
