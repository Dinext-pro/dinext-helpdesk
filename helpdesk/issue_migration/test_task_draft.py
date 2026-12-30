"""Ordinary task creation uses the existing ERPNext link, never the virtual mirror."""
import frappe

from . import browser, runner
from .test_portal import denied


def run():
    browser.guard()
    from .project import context, task_draft
    before = frappe.conf.get("dinext_issue_writer")
    flags = {k: frappe.flags.get(k) for k in ("in_test", "initial_sync", "mute_emails")}
    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        data = browser.seed_task()
        key, target = data["key"], data["ticket"]
        frappe.conf.dinext_issue_writer = "helpdesk"
        frappe.db.set_value("HD Ticket", target, dict(subject=key + " updated", priority="Medium"))
        frappe.set_user(data["other"])
        denied(lambda: task_draft(target))
        frappe.set_user(data["owner"])
        assert context(frappe.get_doc("HD Ticket", target))["can_create_task"]
        task = task_draft(target)
        assert task.is_new() and task.issue == key and task.project == key
        assert task.subject == key + " updated" and task.priority == "Medium"
        assert task.status == "Open" and task.type != "Issue" and not task.get("custom_linked_issue")
        task.insert()
        assert task.name in [row.name for row in context(frappe.get_doc("HD Ticket", target))["tasks"]]
        frappe.conf.dinext_issue_writer = "freeze"
        denied(lambda: task_draft(target))
        frappe.set_user("Administrator")
        frappe.db.set_value("HD Ticket", target, "status", "Closed")
        frappe.conf.dinext_issue_writer = "helpdesk"
        denied(lambda: task_draft(target))
        frappe.db.set_value("HD Ticket", target, "status", "Open")
        frappe.conf.dinext_issue_writer = "freeze"
        runner.reverse_delta(key)
        runner.rollback(key)
        assert frappe.db.get_value("Task", task.name, "issue") == key
        denied(lambda: task_draft(target))
    finally:
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = before
        frappe.flags.update(flags)
        frappe.db.rollback()
    return True
