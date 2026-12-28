"""Compare the public metrics contract before, during and after migration."""
import frappe

from . import browser, browser_cabinet, metrics, runner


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
        frappe.set_user(data["other"])
        try:
            metrics.project_metrics(key)
        except frappe.PermissionError:
            pass
        else:
            raise AssertionError("Project metrics were exposed to the unrelated viewer")
        frappe.set_user("Administrator")
        browser_cabinet.reverse(key)
        assert get(key)["raw"]["issue"] == [{"k": "ЗНО", "c": 1}]
        assert metrics.project_issues(key, details=True)["rows"][0].url == "/app/issue/" + key
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
