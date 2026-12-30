"""T62. Export the effective form order and apply both fixtures twice in a transaction."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import frappe
from frappe.core.doctype.data_import.data_import import export_json
from frappe.modules.import_file import import_doc

from . import browser


def tabs(meta):
    result = {}
    current = ""
    for field in meta.fields:
        if field.fieldtype == "Tab Break":
            current = field.fieldname
        result[field.fieldname] = current
    return result


def assert_layout():
    issue = tabs(frappe.get_meta("Issue", cached=False))
    assert all(issue[field] == "custom_reference" for field in ("contact", "email_account", "project", "company"))
    assert all(issue[field] == "custom_sla" for field in ("service_level_agreement", "response_by"))
    assert all(issue[field] == "custom_response__resolution"
               for field in ("first_response_time", "resolution_time", "user_resolution_time"))
    task = tabs(frappe.get_meta("Task", cached=False))
    assert all(task[field] == "custom_timeline" for field in ("exp_start_date", "exp_end_date",
                                                              "act_start_date", "act_end_date"))
    assert all(task[field] == "custom_dependencies" for field in ("depends_on", "custom_relations"))
    hd = tabs(frappe.get_meta("HD Ticket", cached=False))
    assert all(hd[field] == "reference_tab" for field in ("contact", "email_account"))
    assert hd["sla"] == hd["resolution_by"] == "sla_tab"
    assert hd["first_response_time"] == "response_tab"
    assert hd["user_resolution_time"] == "resolution_tab"


def run():
    browser.guard()
    forms = {"Issue": "dinext_timesheets", "Task": "dinext_project_tasks_gantt"}
    try:
        assert_layout()
        for form, app in forms.items():
            name = f"{form}-main-field_order"
            params = {"doc_type": form, "property": "field_order"}
            frappe.db.set_value("Property Setter", name, "module", None, update_modified=False)
            hooks = [f for f in frappe.get_hooks("fixtures", app_name=app)
                     if isinstance(f, dict) and f.get("dt", f.get("doctype")) == "Property Setter"]
            with TemporaryDirectory() as directory:
                selected = []
                for index, fixture in enumerate(hooks):
                    file = Path(directory, f"fixture-{index}.json")
                    export_json("Property Setter", str(file), filters=fixture.get("filters"),
                                or_filters=fixture.get("or_filters"))
                    selected += [row for row in json.loads(file.read_text(encoding="utf8"))
                                 if row.get("doc_type") == form and row.get("property") == "field_order"]
            assert [row["name"] for row in selected] == [name]
            assert not selected[0].get("module")
            for _ in range(2):
                with patch.object(frappe.db, "commit", side_effect=AssertionError("Fixture committed during test")):
                    import_doc(dict(selected[0]), data_import=True)
                assert frappe.get_all("Property Setter", filters=params, pluck="name") == [name]
                assert_layout()
        data = browser.seed()
        ticket = frappe.get_doc("HD Ticket", data["ticket"])
        from .project import context
        key = data["key"]
        frappe.get_doc(doctype="Contact", name=key, first_name=key).db_insert()
        frappe.get_doc(doctype="Email Account", name=key, email_id=data["owner"],
                       enable_incoming=0, enable_outgoing=0).db_insert()
        frappe.get_doc(doctype="Company", name=key, company_name=key, abbr=key[-5:]).db_insert()
        frappe.db.set_value("Issue", key, "company", key, update_modified=False)
        frappe.db.set_value("HD Ticket", ticket.name, {"user_resolution_time": 360, "contact": key,
                                                      "email_account": key}, update_modified=False)
        ticket.reload()
        assert context(ticket)["response_resolution"]["user_resolution_time"] == 360
        assert context(ticket)["reference"] == {"contact": key, "email_account": key, "company": key}
        reference = {"contact", "email_account", "sla", "response_by", "resolution_by", "first_response_time",
                     "user_resolution_time"}
        restricted = {field for field in reference if ticket.meta.get_field(field).permlevel in (7, 8)}
        assert restricted == reference
        frappe.set_user(data["owner"])
        assert ticket.has_permission("read")
        readable = set(ticket.meta.get_permitted_fieldnames(permission_type="read"))
        assert all(ticket.meta.get_field(field).permlevel == 7 for field in readable & restricted)
        frappe.set_user("Administrator")
        role = "Migration " + data["key"]
        frappe.db.delete("Has Role", {"parent": data["owner"], "parenttype": "User", "role": "HD Customer"})
        frappe.get_doc(doctype="Custom DocPerm", parent="HD Ticket", parenttype="DocType",
                       parentfield="permissions", role=role, permlevel=0, read=1).db_insert()
        frappe.clear_cache(doctype="HD Ticket")
        frappe.clear_cache(user=data["owner"])
        frappe.set_user(data["owner"])
        assert ticket.has_permission("read")
        readable = set(frappe.get_meta("HD Ticket").get_permitted_fieldnames(permission_type="read"))
        assert not readable & restricted
        from helpdesk.helpdesk.doctype.hd_ticket.api import get_one
        view = get_one(ticket.name)
        assert view["subject"] == data["key"]
        assert not any(view.get(field) for field in restricted - {"contact"})
        assert (view.get("contact") or {}).get("name") != key
        assert not context(ticket).get("response_resolution")
        assert not context(ticket).get("reference")
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        for kind in (*forms, "HD Ticket"):
            frappe.clear_cache(doctype=kind)
        browser.invalidate_permissions()
    return True
