"""Acceptance on the main localhost site in a rollback-only transaction."""
from hashlib import sha256
from unittest.mock import patch
import uuid

import frappe


def seed():
    if frappe.local.site != "localhost" or frappe.session.user != "Administrator":
        raise frappe.PermissionError
    tag = "HD-MIG-" + uuid.uuid4().hex[:12]
    project = frappe.new_doc("Project")
    project.update(dict(name=tag, project_name=tag, status="Open", is_active="Yes"))
    project.db_insert()
    issue = frappe.new_doc("Issue")
    issue.update(dict(name=tag, project=tag, subject=tag, issue_type="Инцидент",
                      priority="Высокий", status="Open", description="<p>Проверка</p>",
                      raised_by="migration@example.invalid"))
    issue.db_insert()
    return tag


def run():
    from . import runner
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    baseline = frappe.db.count("HD Ticket")
    try:
        key = seed()
        from . import setup

        prototype = 'frappe.call("dinext_projects.helpdesk_migration.runner.destination");'
        signature = sha256(prototype.encode()).hexdigest()
        frappe.get_doc(doctype="Client Script", name=key, dt="Issue", view="Form",
                       enabled=1, script=prototype).db_insert()
        with (patch.object(setup, "PROTOTYPE_NAVIGATION", key),
              patch.object(setup, "PROTOTYPE_NAVIGATION_HASH", signature),
              patch.object(frappe, "clear_cache") as clear):
            setup.retire_prototype_navigation()
            assert frappe.db.get_value("Client Script", key, "enabled") == 0
            setup.retire_prototype_navigation()
            clear.assert_called_once_with(doctype="Issue")
            edited = prototype + "\n// Locally customized"
            frappe.db.set_value("Client Script", key, {"enabled": 1, "script": edited})
            setup.retire_prototype_navigation()
            assert frappe.db.get_value("Client Script", key, ["enabled", "script"]) == (1, edited)
            clear.assert_called_once_with(doctype="Issue")
        from .inventory import build_manifest
        before = build_manifest(project=key)
        assert before["issues"] == 1
        assert before["unknown"] == {}
        assert before["fingerprint"] == build_manifest(project=key)["fingerprint"]
        original = frappe.get_doc("Issue", key)
        for dt in ("Comment", "Communication", "ToDo"):
            frappe.get_doc(doctype=dt, name=key, reference_doctype="Issue", reference_type="Issue",
                           reference_name=key, content=key, description=key).db_insert()
        assert runner.dry_run(key)["ready"]
        first = runner.apply(key)
        runner.move_links(key)
        runner.move_links(key)
        for dt in ("Comment", "Communication", "ToDo"):
            assert str(frappe.db.get_value(dt, key, "reference_name")) == first
        assert first == runner.apply(key)
        assert frappe.db.count("HD Ticket") == baseline + 1
        ticket = frappe.get_doc("HD Ticket", first)
        assert ticket.subject == key and ticket.description == original.description
        assert ticket.priority == "High" and ticket.ticket_type == "Incident"
        assert ticket.creation == original.creation
        assert runner.resolve_legacy_issue(key) == first
        assert runner.reconcile(key)["ok"]
        assert not runner.destination(key)
        runner.activate(key)
        assert runner.destination(key) == "/helpdesk/tickets/" + first
        assert not runner.destination("no-such-id")
        runner.deactivate(key)
        assert not runner.destination(key)
        frappe.db.set_value("HD Ticket", first, "subject", "Конфликт")
        for action in (runner.apply, runner.rollback):
            try:
                action(key)
            except frappe.ValidationError:
                pass
            else:
                raise AssertionError("Concurrent change overwritten")
        assert frappe.db.get_value("HD Ticket", first, "subject") == "Конфликт"
        frappe.db.set_value("HD Ticket", first, {"subject": key, "modified": ticket.modified,
                                                 "modified_by": ticket.modified_by}, update_modified=False)
        frappe.db.set_value("Issue", key, "subject", "Изменено")
        assert not runner.reconcile(key)["ok"]
        assert before["fingerprint"] != build_manifest(project=key)["fingerprint"]
        assert runner.apply(key) == first
        assert frappe.db.get_value("HD Ticket", first, "subject") == "Изменено"
        runner.rollback(key)
        runner.rollback(key)
        assert not frappe.db.exists("HD Ticket", first)
        assert not runner.destination(key)
        assert frappe.db.count("HD Ticket") == baseline
        for dt in ("Comment", "Communication", "ToDo"):
            assert frappe.db.get_value(dt, key, "reference_name") == key
        frappe.db.set_value("Issue", key, "priority", "High")
        assert not runner.dry_run(key)["ready"]
        assert build_manifest(project=key)["unknown"]["priority"]["High"] == 1
        try:
            runner.apply(key)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Unshipped priority accepted")
        assert frappe.db.count("HD Ticket") == baseline
        assert not frappe.db.exists(runner.JOURNAL, key)
        archived = runner.apply(key, archive_unknown=True)
        assert not frappe.db.get_value("HD Ticket", archived, "priority")
        assert frappe.parse_json(frappe.db.get_value(runner.JOURNAL, key, "archive"))["source"]["priority"] == "High"
        try:
            runner.activate(key)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Activated unsupported source")
        runner.rollback(key)
        assert frappe.db.get_value("Issue", key, "subject") == "Изменено"
    finally:
        frappe.db.rollback()
    return {"rollback": True, "baseline": baseline}
