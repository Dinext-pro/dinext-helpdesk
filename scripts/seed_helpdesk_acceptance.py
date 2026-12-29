"""Set up synthetic legacy configuration on the disposable CI site."""

import os
from pathlib import Path

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from helpdesk.issue_migration import internal, runner
from helpdesk.issue_migration.mapping import shipped


def seed_web_forms():
    for route, issue_type in (("issues", "ЗНО"), ("support-teaching", "Инцидент")):
        name = frappe.db.get_value("Web Form", {"route": route, "doc_type": "Issue"}, "name")
        if name:
            form = frappe.get_doc("Web Form", name)
        else:
            form = frappe.get_doc(
                doctype="Web Form", name=route, title=route, route=route, doc_type="Issue",
                module="Support", published=1, login_required=1, allow_multiple=1, show_list=1,
                allow_comments=1, allow_edit=1,
            )
            form.db_insert()
        for field, value in (("issue_type", issue_type), ("priority", "Средний")):
            options = shipped(field)
            assert value in options
            # Use the shipped values in the synthetic legacy form, including its
            # read-only view after rollback. Frappe v15 renders Link fields as
            # Autocomplete there, whose validation needs an editable input.
            settings = {"fieldtype": "Select", "options": "\n".join(options), "default": value}
            rows = form.get("web_form_fields", {"fieldname": field})
            if not rows:
                form.append("web_form_fields", {"fieldname": field, "label": field, **settings}).db_insert()
                continue
            for row in rows:
                frappe.db.set_value(row.doctype, row.name, settings, update_modified=False)


def isolate_fixture_automation():
    # Each scenario creates the agents and rules it needs on the disposable site.
    frappe.db.set_value("HD Agent", {"is_active": 1}, "is_active", 0)
    frappe.db.set_value("Notification", {"document_type": ["in", ["HD Ticket", "Task"]], "enabled": 1},
                        "enabled", 0)
    frappe.db.set_value("Assignment Rule", {"document_type": "Task", "disabled": 0}, "disabled", 1)


def use_published_conflict_merge_bundle():
    legacy = '"/assets/dinext_common/js/form_conflict_merge.js"'
    bundle = "form-conflict-merge.bundle.js"
    if Path(frappe.get_app_path("dinext_common", "public", "js", "form_conflict_merge.js")).exists():
        return
    source = Path(frappe.get_app_path("dinext_common", "public", "js", bundle))
    if not source.is_file():
        raise RuntimeError("The installed Dinext Common revision is missing the conflict merge bundle")
    # The shipped scripts still name the old path. Exercise the same module in CI.
    for row in frappe.get_all("Client Script", {"enabled": 1, "dt": ["in", ["Issue", "Task", "Project"]]},
                              ["name", "dt", "script"]):
        if legacy in (row.script or ""):
            frappe.db.set_value("Client Script", row.name, "script", row.script.replace(legacy, f'"{bundle}"'))
            frappe.clear_cache(doctype=row.dt)


def seed_project_calendar():
    consultant = "Консультант"
    for doctype, fields in (("Role", {}), ("Project Role", {"enabled": 1})):
        if not frappe.db.exists(doctype, consultant):
            frappe.get_doc(doctype=doctype, name=consultant, role_name=consultant, **fields).db_insert()
    if not frappe.db.exists("Fiscal Year", "2026"):
        frappe.get_doc(
            doctype="Fiscal Year", name="2026", year="2026",
            year_start_date="2026-01-01", year_end_date="2026-12-31", disabled=0,
        ).db_insert()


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
        runner.prepare()
        seed_web_forms()
        seed_project_calendar()
        seed_internal_services()
        use_published_conflict_merge_bundle()
        isolate_fixture_automation()
        frappe.db.commit()
    finally:
        frappe.destroy()


if __name__ == "__main__":
    main()
