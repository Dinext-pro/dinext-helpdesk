"""Exercise the shipped Issue rule against live assignments before and after cutover."""
import json
from pathlib import Path

import frappe

from . import browser, runner
from .test_access import check


def run():
    browser.guard()
    try:
        data = browser.seed()
        key, lead, member = data["key"], data["other"], data["owner"]
        runner.rollback(key)
        fixture = Path(__file__).resolve().parents[1] / "fixtures/doctype_permission.json"
        issue = next(d for d in json.loads(fixture.read_text(encoding="utf-8")) if d["name"] == "Issue_Permissions")
        script = next(c["script"] for c in issue["conditions"] if c["role"] == "Dinext_Team_Lead")
        kind = "DocType Permission Condition"
        rule = frappe.db.get_value(kind, {"parent": "Issue_Permissions", "role": "Dinext_Team_Lead"}, "name")
        assert rule
        frappe.db.set_value(kind, rule, "script", script, update_modified=False)
        for role in ("Dinext_Team_Lead", "Agent"):
            frappe.get_doc(doctype="Has Role", parent=lead, parenttype="User",
                           parentfield="roles", role=role).db_insert()
        frappe.get_doc(doctype="HD Agent", name=lead, user=lead, agent_name=key, is_active=1).db_insert()
        frappe.clear_cache(user=lead)
        frappe.get_doc(doctype="User Group", name=key, user_group_name=key, custom_teamlead=lead).db_insert()
        membership = frappe.get_doc(doctype="User Group Member", parent=key, parenttype="User Group",
                                    parentfield="user_group_members", user=member)
        membership.db_insert()
        todo = frappe.get_doc(doctype="ToDo", status="Open", allocated_to=member, description=key,
                              reference_type="Issue", reference_name=key)
        todo.db_insert()
        todo.update_in_reference()
        frappe.set_user(lead)
        try:
            assert frappe.has_permission("Issue", "read", doc=key)
        finally:
            frappe.set_user("Administrator")
        data["ticket"] = runner.apply(key)
        runner.move_links(key)
        runner.activate(key)
        check(data, lead, True)
        stale = frappe.get_doc(doctype="ToDo", status="Open", allocated_to=member, description=key,
                               reference_type="Issue", reference_name=key)
        stale.db_insert()
        for kind, name, field, changed, original in (
            ("ToDo", todo.name, "status", "Closed", "Open"),
            ("User Group Member", membership.name, "user", lead, member),
            ("User Group", key, "custom_teamlead", member, lead),
        ):
            frappe.db.set_value(kind, name, field, changed, update_modified=False)
            check(data, lead, False)
            frappe.db.set_value(kind, name, field, original, update_modified=False)
            check(data, lead, True)
        frappe.db.delete("ToDo", {"name": stale.name})
        runner.rollback(key)
        frappe.set_user(lead)
        assert frappe.has_permission("Issue", "read", doc=key)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
