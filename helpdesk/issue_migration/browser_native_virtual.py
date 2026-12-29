"""Isolated browser fixture for a Helpdesk ticket with no legacy key."""
import re

import frappe
from frappe.utils import add_days, now_datetime

from . import browser, runner
from .intake import INTAKE, sync_virtual_task
from .virtual_task import PROJECT_FIELD, TASK_FIELD


def seed(direct=False):
    browser.guard()
    if (frappe.db.exists("Notification", {"document_type": ["in", ["Task", "HD Ticket"]], "enabled": 1})
            or frappe.db.exists("Assignment Rule", {"document_type": "Task", "disabled": 0})):
        raise frappe.ValidationError("Deactivate live Task automation before using this fixture")
    try:
        return seed_ticket(direct)
    except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
        frappe.db.rollback()
        browser.invalidate_permissions()
    return seed_ticket(direct)


def seed_ticket(direct):
    if direct:
        data = browser.seed()
        browser.make_agent(data["key"])
        browser.grant_task(data["key"])
    else:
        data = browser.seed_workload()
    key, owner = data["key"], data["owner"]
    project = frappe.get_doc("Project", key)
    project.append("custom_issue_setting", {"issue_type": "ЗНО", "enable_virtual_task": 1}).db_insert()
    now = now_datetime()
    ticket = frappe.get_doc(doctype="HD Ticket", subject=key + " native virtual", raised_by=owner,
                           owner=owner,
                           ticket_type="ЗНО", status="Open", status_category="Open", priority="Medium",
                           opening_date=add_days(now.date(), -2), opening_time=now.time())
    ticket.generate_key()
    ticket.db_insert()
    if direct:
        return dict(data, native_ticket=str(ticket.name), direct=True)
    ticket.reload()
    frappe.get_doc(doctype=INTAKE, name=str(ticket.name), ticket_id=str(ticket.name), project=key,
                   channel="Email", message_key=fixture_message(key)).db_insert()
    sync_virtual_task(ticket, key)
    virtual = frappe.db.get_value(INTAKE, str(ticket.name), "virtual_task")
    if not virtual:
        raise frappe.ValidationError("Expected the native virtual Task")
    frappe.get_doc(doctype="DocShare", share_doctype="Task", share_name=virtual,
                   user=owner, read=1, write=1).db_insert()
    return dict(data, native_ticket=str(ticket.name), native_task=virtual,
                overdue_date=str(add_days(now.date(), -1)))


def fixture_message(key):
    return runner.digest(["browser-native-virtual", key])


def cleanup(key, direct=False, ticket_id=None):
    browser.guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or frappe.db.get_value("Issue", key, "project") != key:
        raise frappe.PermissionError
    owner, _ = browser.users(key)
    if direct:
        ticket = frappe.db.get_value(
            "HD Ticket", {"name": str(ticket_id), "raised_by": owner},
            ["name", PROJECT_FIELD, TASK_FIELD], as_dict=True,
        )
        if not ticket or ticket.get(PROJECT_FIELD) not in (None, "", key):
            raise frappe.PermissionError
        if task := ticket.get(TASK_FIELD):
            filters = {"name": task, "project": key, "type": "Issue", "custom_linked_issue": ["is", "not set"]}
            if not frappe.db.exists("Task", filters):
                raise frappe.PermissionError
            frappe.db.delete("Version", {"ref_doctype": "Task", "docname": task})
            frappe.db.delete("Task", filters)
        frappe.db.delete("Version", {"ref_doctype": "HD Ticket", "docname": ticket.name})
        frappe.db.delete("HD Ticket", {"name": ticket.name})
        return browser.cleanup(key)
    entry = frappe.db.get_value(INTAKE, {"project": key, "message_key": fixture_message(key)},
                                ["name", "ticket_id", "virtual_task"], as_dict=True)
    if not entry or not frappe.db.exists("HD Ticket", {"name": entry.ticket_id, "raised_by": owner,
                                                       "subject": key + " native virtual"}):
        raise frappe.PermissionError
    task = {"name": entry.virtual_task, "project": key, "type": "Issue", "custom_linked_issue": ["is", "not set"]}
    if not frappe.db.exists("Task", task):
        raise frappe.PermissionError
    frappe.db.delete("DocShare", {"share_doctype": "Task", "share_name": entry.virtual_task, "user": owner})
    frappe.db.delete("Version", {"ref_doctype": "Task", "docname": entry.virtual_task})
    frappe.db.delete(INTAKE, {"name": entry.name})
    frappe.db.delete("Task", task)
    frappe.db.delete("HD Ticket", {"name": entry.ticket_id})
    return browser.cleanup(key)
