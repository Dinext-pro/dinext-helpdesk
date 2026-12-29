"""Shared customer identity, collisions, retry and selective rollback."""
import frappe

from . import project, runner, runs
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    try:
        keys = [seed(), seed()]
        name = keys[0]
        frappe.db.set_single_value("ERPNext HD Settings", "enabled", 0)
        frappe.db.set_value("Issue", name, "customer", name)
        missing = runner.dry_run(name)
        assert not missing["ready"] and missing["errors"] == ["Referenced ERP customer does not exist"]
        assert not frappe.db.exists(runner.JOURNAL, name)
        frappe.get_doc(doctype="Customer", name=name, customer_name=name,
                       customer_type="Company").db_insert()
        for key in keys:
            frappe.db.set_value("Issue", key, "customer", name)
        frappe.get_doc(doctype="HD Customer", name=name, customer_name=name).db_insert()
        ambiguous = runner.dry_run(name)
        assert not ambiguous["ready"] and ambiguous["errors"] == ["Customer requires explicit linking"]
        try:
            runner.transfer(keys)
        except frappe.ValidationError as exc:
            assert "explicit linking" in str(exc)
        else:
            raise AssertionError("Matched by name")
        frappe.db.set_value("HD Customer", name, "erpnext_customer", name)
        linked = runner.transfer(keys)
        assert all(frappe.db.get_value("HD Ticket", t, "customer") == name for t in linked.values())
        runner.revert(keys)
        assert frappe.db.exists("HD Customer", name)
        frappe.db.delete("HD Customer", {"name": name})
        assert runner.dry_run(name)["ready"]
        assert not frappe.db.exists("HD Customer", name)
        imported = runner.transfer(keys)
        assert imported == runner.transfer(keys)
        assert frappe.db.get_value("HD Customer", name, "erpnext_customer") == name
        runner.revert(keys[:1])
        assert frappe.db.exists("HD Customer", name)
        runner.revert(keys[1:])
        assert not frappe.db.exists("HD Customer", name)
        assert frappe.db.exists("Customer", name)

        historic = seed()
        contact, mailbox = historic + "-missing-contact", historic + "-missing-mailbox"
        missing_project, company = historic + "-missing-project", historic + "-missing-company"
        previous_owner = historic.lower() + "@example.invalid"
        historical_references = {"contact": contact, "email_account": mailbox, "project": missing_project,
                                 "company": company, "owner": previous_owner, "raised_by": None}
        frappe.db.set_value("Issue", historic, historical_references, update_modified=False)
        report = runs.dry_run(historic, [historic])
        assert report["ready"] and report["omitted_links"] == {historic: ["contact", "email_account"]}
        ticket = runner.apply(historic)
        runner.activate(historic)
        archive = frappe.parse_json(frappe.db.get_value(runner.JOURNAL, historic, "archive"))
        assert {field: archive["source"][field] for field in historical_references} == historical_references
        frappe.get_doc(doctype="Contact", name=contact, first_name=historic).db_insert()
        assert runner.apply(historic) == ticket
        doc = frappe.get_doc("HD Ticket", ticket)
        assert not doc.contact and not doc.email_account
        assert doc.raised_by == archive["source"]["raised_by"]
        details = project.context(doc)
        assert "project" not in details and not details["can_create_task"]
        assert "company" not in details.get("reference", {})
        doc.subject = historic + " updated"
        doc.save()
        assert not doc.raised_by and not doc.contact
        runner.reverse_delta(historic)
        runner.rollback(historic)
        returned = frappe.get_doc("Issue", historic)
        changed = [field for field, value in historical_references.items() if returned.get(field) != value]
        assert not changed, changed
        assert returned.subject == doc.subject
        assert not frappe.db.exists("HD Ticket", ticket)
    finally:
        frappe.db.rollback()
    return True
