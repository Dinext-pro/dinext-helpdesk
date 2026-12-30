"""A new portal request and an unrelated HD ticket assigned to the same viewer."""
import frappe
from frappe.utils import add_days, getdate

from . import browser, browser_portal, portal, runner
from .browser_cabinet import todo
from .intake import INTAKE


def seed():
    browser.guard()
    data = browser_portal.seed()
    key, owner = data["key"], data["owner"]
    for role in ["Dinext_Issue_Creator", *[r.role for r in frappe.get_doc("Workspace", "My Cabinet").roles]]:
        if not frappe.db.exists("Has Role", {"parent": owner, "role": role}):
            frappe.get_doc(doctype="Has Role", parent=owner, parenttype="User",
                           parentfield="roles", role=role).db_insert()
    frappe.clear_cache(user=owner)
    flags = {k: frappe.flags.get(k) for k in ("initial_sync", "mute_emails", "in_test")}
    try:
        frappe.flags.update(initial_sync=True, mute_emails=True, in_test=True)
        frappe.set_user(owner)
        name = portal.submit("issues", key + " portal", key, "Высокий", key)["name"]
    finally:
        frappe.set_user("Administrator")
        frappe.flags.update(flags)
    frappe.db.set_value(INTAKE, name, "project", key)
    todo(key + "-deadline", "HD Ticket", name, owner, getdate())
    native = frappe.new_doc("HD Ticket")
    native.update(dict(subject=key + " independent", raised_by=owner, status="Open", status_category="Open"))
    native.generate_key()
    native.db_insert()
    todo(key + "-independent", "HD Ticket", str(native.name), owner, add_days(getdate(), -1))
    return dict(**data, fresh=name, native=str(native.name))


def reverse(key):
    return browser_portal.reverse(key)


def cleanup(key):
    owner = browser_portal.check(key)
    ref = frappe.db.get_value("ToDo", {"name": key + "-independent", "allocated_to": owner}, "reference_name")
    if not ref or not frappe.db.exists("HD Ticket", {"name": ref, "subject": key + " independent", "raised_by": owner}):
        raise frappe.PermissionError
    frappe.db.delete("ToDo", {"name": key + "-independent", "reference_name": ref, "allocated_to": owner})
    frappe.db.delete("HD Ticket", {"name": ref, "subject": key + " independent"})
    return browser_portal.cleanup(key)
