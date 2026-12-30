"""A migrated owner without an HD role keeps only their existing document read."""
from unittest.mock import patch

import frappe

from . import access, browser, runner


def run():
    browser.guard()
    try:
        data = browser.seed()
        key, owner = data["key"], data["owner"]
        runner.rollback(key)
        frappe.db.delete("Has Role", {"parent": owner, "parenttype": "User", "role": "HD Customer"})
        frappe.clear_cache(user=owner)
        assert frappe.has_permission("Issue", "read", doc=key, user=owner)
        assert not frappe.has_permission("HD Ticket", "read", user=owner)
        ticket = runner.apply(key)
        assert not frappe.db.exists("DocShare", {"share_name": ticket, "share_doctype": "HD Ticket"})
        runner.activate(key)
        share = frappe.db.get_value("DocShare", {"share_name": ticket, "share_doctype": "HD Ticket", "user": owner})
        assert share
        assert runner.reconcile(key)["ok"]

        frappe.set_user(owner)
        assert runner.destination(key) == "/helpdesk/my-tickets/" + ticket
        assert [str(name) for name in frappe.get_list("HD Ticket", filters={"name": ticket}, pluck="name")] == [ticket]
        assert not frappe.has_permission("HD Ticket", "write", doc=ticket)
        assert ticket not in access.shared_tickets(owner)
        from helpdesk.api.doc import get_saved_views, get_ticket_status_labels
        assert not frappe.has_permission("HD View", "read")
        assert get_saved_views() == []
        assert not frappe.has_permission("HD Ticket Status", "read")
        assert [row.name for row in get_ticket_status_labels()] == ["Open"]
        with patch.object(access, "source_access", return_value=False):
            assert not runner.destination(key)
        frappe.set_user(data["other"])
        assert not runner.destination(key)
        frappe.set_user("Administrator")
        assert {"Open", "Closed"} <= {row.name for row in get_ticket_status_labels()}

        frappe.db.set_value("DocShare", share, "write", 1, update_modified=False)
        frappe.set_user(owner)
        assert not frappe.has_permission("HD Ticket", "write", doc=ticket)
        frappe.set_user("Administrator")
        frappe.db.set_value("DocShare", share, "write", 0, update_modified=False)
        runner.deactivate(key)
        assert not frappe.db.exists("DocShare", share)
        runner.activate(key)
        current = frappe.db.get_value("DocShare", {"share_name": ticket, "share_doctype": "HD Ticket", "user": owner})
        assert current
        project = frappe.get_doc("Project", key)
        project.append("custom_issue_setting", {"issue_type": "Инцидент", "enable_virtual_task": 1}).db_insert()
        doc = frappe.get_doc("HD Ticket", ticket)
        doc.subject = key + " with a virtual task"
        doc.save()
        task = frappe.db.get_value("Task", {"type": "Issue", "custom_linked_issue": key})
        assert task
        assert not frappe.db.exists("DocShare", {"share_doctype": "Task", "share_name": task, "user": owner})
        runner.reverse_delta(key)
        runner.rollback(key)
        assert not frappe.db.exists("DocShare", current)
        assert not frappe.db.exists("DocShare", {"share_name": key, "share_doctype": "Issue", "user": owner})
        assert frappe.has_permission("Issue", "read", doc=key, user=owner)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
