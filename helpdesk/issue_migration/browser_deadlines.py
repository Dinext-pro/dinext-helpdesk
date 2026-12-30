"""Single-ticket simulation for Cypress. Never stop the site's scheduler or legacy job."""
from datetime import timedelta
import re
from unittest.mock import patch

import frappe

from . import browser, deadlines, runner


def seed():
    browser.guard()
    if frappe.conf.get("dinext_issue_writer") or frappe.db.exists(
            "Notification", {"document_type": "HD Ticket", "enabled": 1}):
        raise frappe.ValidationError("This test requires local, inactive ticket notifications")
    data = browser.seed()
    key = data["key"]
    runner.rollback(key)
    old = frappe.utils.now_datetime() - timedelta(days=8)
    frappe.db.set_value("Issue", key, dict(status="Replied", resolution_details=key, modified=old),
                        update_modified=False)
    data["ticket"] = runner.apply(key)
    runner.activate(key)
    return data


def check(key):
    browser.guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or not frappe.db.exists("Issue", {
            "name": key, "project": key, "owner": browser.users(key)[0], "resolution_details": key}):
        raise frappe.PermissionError
    return frappe.db.get_value(runner.JOURNAL, {"source_id": key, "active": 1}, "ticket_id")


def run(key):
    ticket = check(key)
    if not ticket:
        raise frappe.PermissionError
    flags = {k: frappe.flags.get(k) for k in ("in_test", "initial_sync", "mute_emails")}
    config = {k: frappe.conf.get(k) for k in ("dinext_issue_writer", "dinext_issue_auto_close_days")}
    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        frappe.conf.dinext_issue_writer = "helpdesk"
        with patch.object(deadlines, "handover_ready", return_value=True), \
                patch.object(deadlines, "is_scheduler_inactive", return_value=False):
            frappe.conf.dinext_issue_auto_close_days = 9
            assert not deadlines.close_replied(only_ticket=ticket)
            frappe.conf.dinext_issue_auto_close_days = 7
            assert deadlines.close_replied(only_ticket=ticket) == 1
            assert not deadlines.close_replied(only_ticket=ticket)
        assert not frappe.db.exists("Email Queue", {"reference_doctype": runner.TICKET, "reference_name": ticket})
    finally:
        frappe.flags.update(flags)
        frappe.conf.update(config)
    return True


def cleanup(key):
    ticket = check(key)
    if ticket and frappe.db.get_value(runner.TICKET, ticket, "status") == "Closed":
        runner.reverse_delta(key)
        runner.rollback(key)
        assert frappe.db.get_value("Issue", key, "status") == "Closed"
        frappe.db.delete("Comment", {"reference_doctype": "Issue", "reference_name": key})
        frappe.db.delete("Version", {"ref_doctype": "Issue", "docname": key})
        frappe.db.delete("Version", {"ref_doctype": runner.TICKET, "docname": ticket})
    return browser.cleanup(key)
