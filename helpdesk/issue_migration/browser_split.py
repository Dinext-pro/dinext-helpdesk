"""One synthetic split per browser scenario, with an explicit freeze and verified cleanup."""
import re

import frappe

from . import browser, runner
from .intake import INTAKE, reverse_new
from .test_split import prepare


def seed():
    browser.guard()
    if frappe.conf.get("dinext_issue_writer") or not frappe.get_hooks("hd_split_ticket"):
        raise frappe.ValidationError("Expected local transition hooks")
    if frappe.db.exists("Notification", {"document_type": runner.TICKET, "enabled": 1}):
        raise frappe.ValidationError("Ticket notifications must be inactive for this test")
    return prepare()


def check(key):
    browser.guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or not frappe.db.exists("Issue", {
            "name": key, "project": key, "owner": browser.users(key)[0]}):
        raise frappe.PermissionError


def reverse(key):
    check(key)
    row = frappe.db.get_value(INTAKE, {"message_key": runner.digest(["split", key + "-reply"])},
                              ["name", "issue", "archive"], as_dict=True)
    if not row:
        return None
    proof = frappe.parse_json(row.archive)["split"]
    if proof["anchor"] != key + "-reply" or proof["subject"] != key + " split":
        raise frappe.PermissionError
    if not row.issue:
        assert frappe.db.get_value(runner.JOURNAL, key, "ticket_id") == proof["parent"]
        before = frappe.conf.get("dinext_issue_writer")
        try:
            frappe.conf.dinext_issue_writer = "freeze"
            runner.reverse_delta(key)
            row.issue = reverse_new(row.name)
            runner.rollback(key)
        finally:
            frappe.conf.dinext_issue_writer = before
    assert frappe.db.get_value("Issue", row.issue, "issue_split_from") == key
    for suffix, name in (("-sent", key), ("-reply", row.issue)):
        assert frappe.db.exists("Communication", {"name": key + suffix, "reference_doctype": "Issue",
                                                  "reference_name": name})
    return dict(issue=row.issue, ticket=row.name)


def cleanup(key):
    result = reverse(key)
    if result:
        issue = result["issue"]
        if not frappe.db.exists("Issue", {"name": issue, "project": key, "subject": key + " split"}):
            raise frappe.PermissionError
        frappe.db.delete("Communication", {"name": key + "-reply", "reference_doctype": "Issue",
                                           "reference_name": issue})
        frappe.db.delete("Issue", {"name": issue, "issue_split_from": key})
        frappe.db.delete(INTAKE, {"name": result["ticket"], "issue": issue})
    return browser.cleanup(key)
