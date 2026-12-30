"""Compare the public metrics contract before, during and after migration."""
import frappe

from . import browser, browser_cabinet, metrics, runner


def check_new_project_tickets(key, legacy_row):
    from .virtual_task import set_project

    project = frappe.get_doc("Project", key)
    project.append("custom_issue_setting", {"issue_type": "Инцидент", "enable_virtual_task": 1}).db_insert()
    names = []
    for ticket_type, virtual in (("Incident", True), ("ЗНИ", False)):
        ticket = frappe.get_doc(
            doctype="HD Ticket", subject=f"{key} {ticket_type}", status="Open", status_category="Open",
            priority="Medium", ticket_type=ticket_type, raised_by="fixture@example.invalid",
        )
        ticket.generate_key()
        ticket.db_insert()
        assert bool(set_project(str(ticket.name), key)) == virtual
        names.append(str(ticket.name))

    result = metrics.project_issues(key, details=True)
    assert (result["count"], result["open_count"]) == (3, 2)
    assert {row.name for row in result["rows"]} == {legacy_row, *names}
    assert {row.url for row in result["rows"] if row.name in names} == {
        "/helpdesk/tickets/" + name for name in names
    }
    assert {row.name for row in metrics.project_issues(key, open_only=True, details=True)["rows"]} == set(names)
    counts = metrics.project_metrics(key)
    assert counts["total_tasks"] == 5
    assert {row["k"]: row["c"] for row in counts["raw"]["issue"]} == {"ЗНО": 1, "Инцидент": 1, "ЗНИ": 1}


def run():
    browser.guard()
    from frappe.handler import execute_cmd
    from werkzeug.test import EnvironBuilder
    from werkzeug.wrappers import Request

    def get(project):
        saved = frappe.local.form_dict, getattr(frappe.local, "request", None)
        builder = EnvironBuilder(method="GET", path="/api/method/get_project_metrics")
        try:
            frappe.local.form_dict = frappe._dict(project=project)
            frappe.local.request = Request(builder.get_environ())
            assert frappe.override_whitelisted_method("get_project_metrics").endswith(".metrics.project_metrics")
            return execute_cmd("get_project_metrics")
        finally:
            frappe.local.form_dict, frappe.local.request = saved
            builder.close()

    try:
        from . import cards

        assert cards.result not in frappe.whitelisted
        report_hooks = frappe.get_hooks("override_doctype_class").get("Report", [])
        assert "helpdesk.issue_migration.reports.IssueReports" not in report_hooks
        data = browser_cabinet.seed()
        key = data["key"]
        before = get(key)
        assert before["total_tasks"] == 4
        assert before["raw"]["issue"] == [{"k": "Инцидент", "c": 1}]
        original = frappe.get_doc("Server Script", "Get Project Metrics V2")
        saved = frappe.local.form_dict
        try:
            frappe.local.form_dict = frappe._dict(project=key)
            original.execute_method()
            legacy = frappe.response.pop("message")
        finally:
            frappe.local.form_dict = saved
        assert legacy["total_tasks"] == before["total_tasks"]
        for group in ("status", "priority", "issue"):
            by_key = lambda result: {r["k"]: r["c"] for r in result["raw"][group]}
            assert by_key(legacy) == by_key(before)
        ticket = browser_cabinet.transfer(key)["ticket"]
        assert get(key) == before
        request = metrics.project_issues(key, details=True)
        assert (request["count"], request["open_count"]) == (1, 0)
        assert request["rows"][0].url == "/helpdesk/tickets/" + ticket
        assert metrics.project_issues(key, open_only=True)["count"] == 0
        frappe.db.set_value("HD Ticket", ticket, "ticket_type", "ЗНО", update_modified=False)
        assert get(key)["raw"]["issue"] == [{"k": "ЗНО", "c": 1}]
        check_new_project_tickets(key, ticket)
        frappe.set_user(data["other"])
        try:
            metrics.project_metrics(key)
        except frappe.PermissionError:
            pass
        else:
            raise AssertionError("Project metrics were exposed to the unrelated viewer")
        frappe.set_user("Administrator")
        browser_cabinet.reverse(key)
        assert {row["k"]: row["c"] for row in get(key)["raw"]["issue"]} == {"ЗНО": 1, "Инцидент": 1, "ЗНИ": 1}
        assert "/app/issue/" + key in {row.url for row in metrics.project_issues(key, details=True)["rows"]}
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
