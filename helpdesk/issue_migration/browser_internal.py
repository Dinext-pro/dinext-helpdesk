"""A synthetic portal transfer, without inserting Employee records in the live HR directory."""
import frappe

from . import browser_portal, internal, runner


def seed():
    data = browser_portal.seed()
    key = data["key"]
    runner.rollback(key)
    company, services = internal.policy()
    frappe.db.set_value("Issue", key, dict(company=company, issue_type=services[0], custom_portal_employee=key,
                        custom_portal_name=key + " employee", custom_portal_department=key + " division"))
    data["ticket"] = runner.apply(key)
    runner.activate(key)
    return data


def verify(key):
    owner = browser_portal.check(key)
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    assert frappe.db.exists("HD Ticket", dict(name=name, owner=owner, raised_by=owner, status="Open"))
    info = internal.stored(name)
    assert info["custom_portal_employee"] == key and info["custom_portal_name"] == key + " employee"
    assert info["custom_portal_department"] == key + " division"
    assert all(frappe.db.get_value("Issue", key, k) == v for k, v in info.items())
    return True


def cleanup(key):
    browser_portal.check(key)
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    if name:
        runner.reverse_delta(key)
        runner.rollback(key)
        frappe.db.delete("Version", {"ref_doctype": runner.TICKET, "docname": name})
        frappe.db.delete("Version", {"ref_doctype": "Issue", "docname": key})
    return browser_portal.cleanup(key)
