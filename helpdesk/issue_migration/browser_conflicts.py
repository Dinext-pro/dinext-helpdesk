"""Second writer for Cypress. Only the exact synthetic ticket may be modified."""
import frappe

from . import browser, browser_split, runner


def seed():
    return browser_split.seed()


def edit(key):
    browser_split.check(key)
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    if not name or not frappe.db.exists("HD Ticket", {"name": name, "subject": key, "owner": browser.users(key)[0]}):
        raise frappe.PermissionError
    # No realtime notification. Emulate an update missed while the client is disconnected.
    frappe.db.set_value("HD Ticket", name, "subject", key + " concurrent")
    return True


def add_activity(key, phase):
    browser_split.check(key)
    if phase not in ("offline", "live"):
        raise frappe.ValidationError("Unexpected activity phase")
    offline = phase == "offline"
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    expected = key + (" final" if offline else " after disconnect")
    if not name or not frappe.db.exists("HD Ticket", {"name": name, "subject": expected,
                                                     "owner": browser.users(key)[0]}):
        raise frappe.PermissionError
    if offline:
        frappe.db.set_value("HD Ticket", name, "subject", key + " after disconnect")
    comment = frappe.get_doc(doctype="Comment", name=f"{key}-{phase}", reference_doctype="HD Ticket",
                             reference_name=name, comment_type="Comment", content=f"{key} {phase} note")
    comment.db_insert()
    if not offline:
        comment.notify_change("add")
    return True


def cleanup(key):
    browser_split.check(key)
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    if name:
        frappe.db.delete("Comment", {"name": ["in", [key + "-offline", key + "-live"]],
                                     "reference_doctype": "HD Ticket", "reference_name": name})
        runner.reverse_delta(key)
        runner.rollback(key)
        frappe.db.delete("Version", {"ref_doctype": "HD Ticket", "docname": name})
        frappe.db.delete("Version", {"ref_doctype": "Issue", "docname": key})
    return browser.cleanup(key)
