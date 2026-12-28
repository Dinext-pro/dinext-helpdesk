"""An explicit grant follows its ticket, but a native share cannot bypass the Issue ACL."""
import frappe

from . import browser, runner
from .test_access import check


def run():
    browser.guard()
    try:
        data = browser.seed()
        key, peer = data["key"], data["other"]
        runner.rollback(key)
        share = frappe.get_doc(doctype="DocShare", share_doctype="Issue", share_name=key,
                               user=peer, read=1, write=0, share=0)
        share.db_insert()
        frappe.set_user(peer)
        try:
            assert frappe.has_permission("Issue", "read", doc=key)
            assert not frappe.has_permission("Issue", "write", doc=key)
        finally:
            frappe.set_user("Administrator")
        data["ticket"] = runner.apply(key)
        runner.move_links(key)
        check(data, peer, False)
        runner.activate(key)
        check(data, peer, True)
        ticket = data["ticket"]
        assert not frappe.has_permission("HD Ticket", "write", doc=ticket, user=peer)
        assert not frappe.has_permission("HD Ticket", "share", doc=ticket, user=peer)
        frappe.db.set_value("DocShare", share.name, "read", 0, update_modified=False)
        check(data, peer, False)
        frappe.db.set_value("DocShare", share.name, "read", 1, update_modified=False)
        check(data, peer, True)
        runner.rollback(key)
        assert frappe.db.get_value("DocShare", share.name, ["share_doctype", "share_name"]) == ("Issue", key)
        data["ticket"] = runner.apply(key)
        runner.move_links(key)
        runner.activate(key)
        frappe.db.set_value("DocShare", share.name, "write", 1, update_modified=False)
        assert not frappe.has_permission("HD Ticket", "write", doc=data["ticket"], user=peer)
        rejected_delta(key)
        frappe.db.delete("DocShare", {"name": share.name})
        check(data, peer, False)
        runner.reverse_delta(key)
        runner.rollback(key)
        assert not frappe.db.exists("DocShare", share.name)
        editor = frappe.get_doc(doctype="DocShare", share_doctype="Issue", share_name=key,
                                user=peer, read=1, write=1, share=1)
        editor.db_insert()
        data["ticket"] = runner.apply(key)
        runner.move_links(key)
        runner.activate(key)
        frappe.set_user(peer)
        try:
            for right in ("read", "write", "share"):
                assert frappe.has_permission("HD Ticket", right, doc=data["ticket"]), right
            assert not frappe.has_permission("HD Ticket", "delete", doc=data["ticket"])
        finally:
            frappe.set_user("Administrator")
        frappe.db.set_value("DocShare", editor.name, {"write": 0, "share": 0}, update_modified=False)
        runner.reverse_delta(key)
        runner.rollback(key)
        assert frappe.db.get_value("DocShare", editor.name, ["share_doctype", "read", "write", "share"]) == (
            "Issue", 1, 0, 0)
        frappe.db.delete("DocShare", {"name": editor.name})
        data["ticket"] = runner.apply(key)
        runner.activate(key)
        frappe.get_doc(doctype="DocShare", share_doctype="HD Ticket", share_name=data["ticket"],
                       user=peer, read=1).db_insert()
        check(data, peer, False)
        rejected_delta(key)
    finally:
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True


def rejected_delta(key):
    try:
        runner.reverse_delta(key)
    except frappe.ValidationError:
        return
    raise AssertionError("Unapproved HD grant copied to Issue")
