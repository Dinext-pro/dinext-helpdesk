"""Customer portal Cypress fixtures. Only the synthetic owner is enrolled."""
import re

import frappe

from . import browser, runner
from .intake import INTAKE, reverse_new
from .portal import PILOT


def seed():
    browser.guard()
    if frappe.conf.get("dinext_issue_writer") or frappe.db.exists("Role", PILOT):
        raise frappe.ValidationError("This scenario requires an unused portal pilot")
    if frappe.db.exists("HD Agent", {"is_active": 1}) or frappe.db.exists(
            "Notification", {"document_type": "HD Ticket", "enabled": 1}):
        raise frappe.ValidationError("Do not generate real notifications during portal tests")
    data = browser.seed()
    key = data["key"]
    runner.rollback(key)
    frappe.db.set_value("Issue", key, {"via_customer_portal": 1, "subject": "Historical portal request"})
    data["ticket"] = runner.apply(key)
    runner.activate(key)
    frappe.db.delete("Has Role", {"parent": data["owner"], "parenttype": "User",
                                  "role": "Dinext_Issue_Creator"})
    frappe.get_doc(doctype="Role", name=PILOT, role_name=PILOT, desk_access=0).db_insert()
    frappe.get_doc(doctype="Has Role", name=key, parent=data["owner"], parenttype="User",
                   parentfield="roles", role=PILOT).db_insert()
    if not frappe.db.exists("HD Ticket Type", "ЗНО"):
        frappe.get_doc(doctype="HD Ticket Type", name="ЗНО", description=key, disabled=0).db_insert()
    frappe.clear_cache(user=data["owner"])
    return data


def check(key):
    browser.guard()
    owner = browser.users(key)[0]
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or not frappe.db.exists(
            "Has Role", {"name": key, "parent": owner, "parenttype": "User", "role": PILOT}):
        raise frappe.PermissionError
    return owner


def reverse(key):
    owner = check(key)
    names = frappe.get_all("HD Ticket", filters={"subject": key + " portal", "owner": owner}, pluck="name")
    if len(names) != 1:
        raise frappe.ValidationError("Expected one new ticket")
    target = str(names[0])
    if frappe.db.get_value(INTAKE, target, "channel") != "issues":
        raise frappe.PermissionError
    previous = frappe.conf.get("dinext_issue_writer")
    try:
        frappe.conf.dinext_issue_writer = "freeze"
        issue = reverse_new(target)
        assert reverse_new(target) == issue
    finally:
        frappe.conf.dinext_issue_writer = previous
    restored = frappe.get_doc("Issue", issue)
    assert restored.owner == owner and restored.priority == "Высокий" and restored.issue_type == "ЗНО"
    assert not frappe.db.exists("Email Queue", {"reference_doctype": "Issue", "reference_name": issue})
    messages = frappe.db.count("Communication", {"reference_doctype": "Issue", "reference_name": issue})
    files = frappe.get_all("File", filters={"attached_to_doctype": "Issue", "attached_to_name": issue},
                           pluck="name")
    for name in files:
        checked_file(name, owner, key)
    return dict(issue=issue, ticket=target, messages=messages, attachments=len(files))


def checked_file(name, owner, key):
    doc = frappe.get_doc("File", name)
    if doc.owner != owner or not doc.is_private or not doc.file_name.startswith(key + "-upload"):
        raise frappe.PermissionError
    content = doc.get_content()
    if isinstance(content, bytes):
        content = content.decode()
    if content != "Portal file " + key:
        raise frappe.PermissionError
    return doc


def cleanup(key):
    owner = check(key)
    historical = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    if historical and frappe.db.exists("Communication", {
            "reference_doctype": runner.TICKET, "reference_name": historical,
            "sender": owner, "content": ["like", "%Historical follow-up " + key + "%"]}):
        runner.reverse_delta(key)
        runner.rollback(key)
        frappe.db.delete("Communication", {"reference_doctype": "Issue", "reference_name": key,
                                           "sender": owner, "content": ["like", "%Historical follow-up " + key + "%"]})
        frappe.db.delete("Version", {"ref_doctype": "Issue", "docname": key})
        frappe.db.delete("Version", {"ref_doctype": runner.TICKET, "docname": historical})
    if frappe.db.exists("HD Ticket", {"subject": key + " portal", "owner": owner}):
        reverse(key)
    for name in frappe.get_all("File", filters={"owner": owner, "file_name": ["like", key + "-upload%"]},
                               pluck="name"):
        checked_file(name, owner, key).delete(ignore_permissions=True)
    for issue in frappe.get_all("Issue", filters={"owner": owner, "subject": key + " portal"}, pluck="name"):
        row = frappe.db.get_value(INTAKE, {"issue": issue, "channel": "issues"}, ["name", "archive"], as_dict=True)
        if not row or frappe.parse_json(row.archive)["portal"]["owner"] != owner:
            raise frappe.PermissionError
        for item in frappe.parse_json(row.archive)["links"]:
            kind = item["doctype"]
            if kind == "File" and not frappe.db.exists("File", item["row"]["name"]):
                continue
            if kind == "ToDo" and item["row"]["name"] == key + "-deadline" and item["row"]["allocated_to"] == owner:
                frappe.db.delete("ToDo", {"name": key + "-deadline", "allocated_to": owner,
                                         "reference_type": "Issue", "reference_name": issue})
                continue
            if kind not in ("Communication", "Comment", "Tag Link", "Communication Link", "Document Follow"):
                frappe.throw("Check unexpected portal test references")
            frappe.db.delete(kind, {"name": item["row"]["name"]})
        frappe.db.delete("Version", {"ref_doctype": "HD Ticket", "docname": row.name})
        frappe.db.delete("Issue", {"name": issue, "owner": owner})
        frappe.db.delete(INTAKE, {"name": row.name})
    frappe.db.delete("Has Role", {"name": key, "role": PILOT, "parent": owner})
    if not frappe.db.exists("Has Role", {"role": PILOT}):
        frappe.db.delete("Role", {"name": PILOT})
    if not frappe.db.exists("HD Ticket", {"ticket_type": "ЗНО"}):
        frappe.db.delete("HD Ticket Type", {"name": "ЗНО", "description": key})
    return browser.cleanup(key)
