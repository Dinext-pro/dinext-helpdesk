"""Verify that native HD access cannot bypass Issue permissions."""
import frappe

from . import browser, runner


def check(data, user, expected):
    from frappe.desk.reportview import get_count
    from .access import readable_tickets

    frappe.set_user(user)
    previous = getattr(frappe.local, "form_dict", None)
    try:
        ticket = data["ticket"]
        doc = frappe.get_doc("HD Ticket", ticket)
        direct = bool(frappe.has_permission("HD Ticket", "read", doc=doc))
        batched = bool(readable_tickets([frappe._dict(name=ticket)]))
        listed = bool(frappe.get_list("HD Ticket", filters={"name": ticket}, fields=["name"]))
        linked = bool(runner.destination(data["key"]))
        frappe.local.form_dict = frappe._dict(doctype="HD Ticket",
            filters=frappe.as_json([["HD Ticket", "name", "=", ticket]]))
        count = get_count()
        assert (direct, batched, listed, linked, count) == (expected, expected, expected, expected, int(expected)), (
            direct, batched, listed, linked, count, expected)
    finally:
        frappe.local.form_dict = previous
        frappe.set_user("Administrator")


def run():
    browser.guard()
    try:
        data = browser.seed()
        key = data["key"]
        check(data, data["owner"], True)
        check(data, data["other"], False)
        if "frappe_comment_xt" in frappe.get_installed_apps():
            from frappe.desk.form.load import get_docinfo
            from frappe.utils.response import build_response
            from helpdesk.extends.comment import filter_desk_notes

            path = "frappe_comment_xt.overrides.whitelist.comment.get_all_replies"
            get_all_replies = frappe.get_attr(frappe.override_whitelisted_method(path))
            parent = None
            for _ in range(2):
                note = frappe.get_doc(doctype="Comment", reference_doctype="HD Ticket",
                                      reference_name=data["ticket"], comment_type="Comment",
                                      content=key, custom_reply_to=parent or "")
                note.db_insert()
                parent = note.name
            assert get_all_replies("HD Ticket", data["ticket"])
            frappe.set_user(data["owner"])
            try:
                get_docinfo(doctype="HD Ticket", name=data["ticket"])
                response = build_response("json")
                filter_desk_notes(response)
                info = response.get_json()["docinfo"]
                assert str(info["name"]) == str(data["ticket"]) and not info["comments"]
                assert not get_all_replies("HD Ticket", data["ticket"])
                assert not get_all_replies("hd ticket", data["ticket"])
            finally:
                frappe.set_user("Administrator")
            frappe.db.delete("Comment", {"reference_doctype": "HD Ticket", "reference_name": data["ticket"]})
        runner.deactivate(key)
        check(data, data["owner"], False)
        runner.activate(key)
        # Native Helpdesk would allow raised_by. The second user lacks Issue rights.
        frappe.db.set_value("HD Ticket", data["ticket"], "raised_by", data["other"])
        check(data, data["other"], False)
    finally:
        frappe.db.rollback()
        frappe.clear_cache(doctype="Issue")
    return True
