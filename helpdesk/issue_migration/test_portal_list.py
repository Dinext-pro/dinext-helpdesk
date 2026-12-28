"""Only approved portal routes may list historical and registered ticket IDs."""
import frappe

from . import browser, runner
from .test_portal import denied


def run():
    browser.guard()
    from .portal import destination, list_data, restored_form, submit
    from .access import source_access
    from helpdesk.helpdesk.doctype.hd_ticket.api import get_one
    from doctype_permission.doctype_permission.utils import has_permission

    flags = {k: frappe.flags.get(k) for k in ("in_test", "initial_sync", "mute_emails")}
    writer = frappe.conf.get("dinext_issue_writer")
    def web_context(route, key):
        previous = (getattr(frappe.local, "form_dict", None), getattr(frappe.local, "path", None))
        try:
            frappe.local.form_dict = frappe._dict(name=key, is_read=1)
            frappe.local.path = f"{route}/{key}"
            context = frappe._dict()
            frappe.get_doc("Web Form", {"route": route, "doc_type": "Issue"}).get_context(context)
            return context
        finally:
            frappe.local.form_dict, frappe.local.path = previous

    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        runner.prepare()
        data = browser.seed()
        owner, other, key = data["owner"], data["other"], data["key"]
        runner.rollback(key)
        frappe.db.set_value("Issue", key, {"via_customer_portal": 1, "subject": "Historical portal request"})
        target = runner.apply(key)
        runner.activate(key)
        issue = frappe.get_doc("Issue", key)
        frappe.set_user(owner)
        assert has_permission(issue) is None
        frappe.set_user(other)
        assert has_permission(issue) is False
        for route in ("issues", "support-teaching"):
            denied(lambda: web_context(route, key))
        frappe.set_user("Administrator")
        frappe.db.delete("Has Role", {"parent": owner, "role": "Dinext_Issue_Creator"})
        frappe.clear_cache(user=owner)
        form = frappe.get_doc("Web Form", {"route": "support-teaching"})
        field = next(row for row in form.web_form_fields if row.fieldname == "issue_type")
        frappe.db.set_value("Web Form Field", field.name, "default", "Инцидент")
        independent = frappe.get_doc(doctype="HD Ticket", subject=key + " independent",
                                     raised_by=owner, owner=owner, status="Open")
        independent.db_insert()
        frappe.conf.dinext_issue_writer = "helpdesk"
        frappe.set_user(owner)
        assert not frappe.has_permission("Issue", "read", doc=key)
        assert not frappe.has_permission("Issue", "read")
        assert has_permission(issue) is False
        for route in ("issues", "support-teaching"):
            assert not web_context(route, key).has_delete_permission
        assert not source_access(key, target, owner, "write")
        assert runner.destination(key) == "/helpdesk/my-tickets/" + target
        assert get_one(target)["subject"] == "Historical portal request"
        assert frappe.has_permission("HD Ticket", "read", doc=independent.name)
        args = dict(subject=key + " public", description="sample", priority="Средний", request_id=key)
        regular = submit(route="issues", **args)["name"]
        denied(lambda: submit(route="support-teaching", **args))

        def listing(route, **params):
            return list_data(route=route, rows=["name", "subject"], **params)

        from urllib.parse import parse_qs, urlsplit
        for route in ("issues", "support-teaching"):
            for suffix in ("", "/", "/list", "/list/"):
                assert destination("/" + route + suffix) == "/helpdesk/my-tickets?dinext_form=" + route
            result = listing(route)
            query = parse_qs(urlsplit(destination("/" + route, {"txt": "пример & a", "status": "Open"})).query)
            assert query["issue_search"] == ["пример & a"]
            assert frappe.parse_json(query["filters"][0]) == [["status", "=", "Open"]]
            assert result["can_create"] == (route == "issues")
            expected = {target, regular} if route == "issues" else {target}
            assert {str(row.name) for row in result["data"]} == expected
            assert result["total_count"] == len(expected)
            assert listing(route, page_length=1)["row_count"] == 1
            by_id = listing(route, text=key, filters=[["subject", "=", "Historical portal request"]])
            assert by_id["total_count"] == 1 and by_id["data"][0]["issue_key"] == key
            assert listing(route, text="public")["total_count"] == (1 if route == "issues" else 0)
            assert listing(route, text="%_")["total_count"] == 0
            assert listing(route, filters=[["status", "=", "Closed"]])["total_count"] == 0
            assert not frappe.flags.get("dinext_portal_list")
        assert frappe.get_list("HD Ticket", filters={"name": independent.name})
        denied(lambda: destination("/issues", {"status": "non-shipped"}))
        denied(lambda: listing("unknown"))
        frappe.set_user(other)
        for route in ("issues", "support-teaching"):
            assert listing(route, text=key)["total_count"] == 0
        assert not runner.destination(key)
        denied(lambda: get_one(target))
        frappe.set_user("Administrator")
        assert not listing("issues", filters=[["name", "=", independent.name]])["data"]
        frappe.set_user("Guest")
        assert not destination("/issues")
        denied(lambda: listing("issues"))
        frappe.set_user(owner)
        frappe.conf.dinext_issue_writer = "issue"
        assert not destination("/issues/list")
        denied(lambda: listing("issues"))
        assert not restored_form("/helpdesk/my-tickets", {})
        assert not restored_form("/helpdesk/my-tickets", {"dinext_form": "//other.test"})
        for route in ("issues", "support-teaching"):
            args = {"dinext_form": route, "issue_search": "A&B"}
            assert restored_form("/helpdesk/my-tickets", args) == f"/{route}?txt=A%26B"
            assert restored_form("/helpdesk/my-tickets/new", args) == f"/{route}/new"
            assert not restored_form("/helpdesk/my-tickets/123", args)
    finally:
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = writer
        frappe.flags.update(flags)
        frappe.db.rollback()
        frappe.clear_cache(doctype="Issue")
    return True
