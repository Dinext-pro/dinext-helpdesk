"""Set up synthetic legacy configuration on the disposable CI site."""

import os
from pathlib import Path

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from helpdesk.issue_migration import internal


def seed_web_forms():
    for route, issue_type in (("issues", "ЗНО"), ("support-teaching", "Инцидент")):
        if frappe.db.exists("Web Form", {"route": route}):
            continue
        form = frappe.get_doc(
            doctype="Web Form", name=route, title=route, route=route, doc_type="Issue",
            module="Support", published=1, login_required=1, allow_multiple=1, show_list=1,
            allow_comments=1, allow_edit=1,
        )
        form.db_insert()
        for index, (field, value) in enumerate(
            (("issue_type", issue_type), ("priority", "Средний")), start=1
        ):
            form.append("web_form_fields", {
                "fieldname": field, "fieldtype": "Data", "label": field, "default": value, "idx": index,
            }).db_insert()


def seed_internal_services():
    if internal.policy()[1]:
        return
    company = frappe.db.get_value("Company", {"name": "_Test Company"}) or frappe.db.get_value("Company", {})
    assert company, "ERPNext test setup must create a synthetic company"
    kinds = ["Migration CI Service A", "Migration CI Service B"]
    missing = [
        {"fieldname": field, "label": field, "fieldtype": "Data"}
        for field in internal.FIELDS if not frappe.get_meta("Issue").has_field(field)
    ]
    if missing:
        create_custom_fields({"Issue": missing})
    for kind in kinds:
        frappe.get_doc(doctype="Issue Type", name=kind, issue_type=kind).db_insert()
        rule = frappe.get_doc(
            doctype="Assignment Rule", name=kind, document_type="Issue", rule="Round Robin",
            priority=10, assign_condition=f"company == {company!r} and issue_type == {kind!r}",
            close_condition="status == 'Resolved'", description="Synthetic Helpdesk CI rule",
        )
        rule.db_insert()
        rule.append("assignment_days", {"day": frappe.utils.now_datetime().strftime("%A")}).db_insert()
    frappe.get_doc(
        doctype="Server Script", name=internal.SCRIPT, reference_doctype="Issue",
        doctype_event="Before Validate", script_type="DocType Event", disabled=0,
        script=f"if doc.company == {company!r} and doc.issue_type in {kinds!r}:\n    pass",
    ).db_insert()


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("Fixtures are for the disposable GitHub Actions site")
    bench = Path(__file__).resolve().parents[3]
    os.chdir(bench / "sites")
    frappe.init(site="localhost", sites_path=str(bench / "sites"))
    frappe.connect()
    frappe.set_user("Administrator")
    try:
        seed_web_forms()
        seed_internal_services()
        frappe.db.commit()
    finally:
        frappe.destroy()


if __name__ == "__main__":
    main()
