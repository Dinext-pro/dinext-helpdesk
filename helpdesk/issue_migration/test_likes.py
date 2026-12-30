"""D13. Keep private favourites and Like comments through a round trip."""
import frappe

from . import runner
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    try:
        key = seed()
        peer = key.lower() + "@example.invalid"
        before = runner.encode([peer, "Administrator"])
        frappe.db.set_value("Issue", key, "_liked_by", before, update_modified=False)
        for suffix, owner, kind in (("self", "Administrator", "Like"), ("peer", peer, "Like"),
                                    ("note", "Administrator", "Comment")):
            frappe.get_doc(doctype="Comment", name=key + suffix, owner=owner, comment_type=kind,
                           reference_doctype="Issue", reference_name=key, content=key).db_insert()
        name = runner.apply(key)
        assert frappe.db.get_value("HD Ticket", name, "_liked_by") == before
        runner.move_links(key)
        runner.activate(key)
        assert frappe.db.get_value("HD Ticket", name, "_liked_by") == before
        frappe.db.delete("Comment", {"name": key + "self"})
        def reject():
            try:
                runner.reverse_delta(key)
            except frappe.ValidationError:
                return
            raise AssertionError("Inconsistent Like history accepted")
        reject()
        frappe.db.set_value("HD Ticket", name, "_liked_by", '["x","x"]', update_modified=False)
        reject()
        frappe.db.set_value("HD Ticket", name, "_liked_by", runner.encode([peer]), update_modified=False)
        frappe.db.savepoint("missing_note")
        frappe.db.delete("Comment", {"name": key + "note"})
        reject()
        frappe.db.rollback(save_point="missing_note")
        assert "_liked_by" in runner.reverse_delta(key)
        runner.rollback(key)
        assert frappe.db.get_value("Issue", key, "_liked_by") == runner.encode([peer])
        for suffix in ("note", "peer"):
            assert frappe.db.get_value("Comment", key + suffix, "reference_doctype") == "Issue"
        assert not frappe.db.exists("Comment", key + "self")
        fresh = seed()
        target = runner.apply(fresh)
        runner.activate(fresh)
        frappe.db.set_value("HD Ticket", target, "_liked_by", before, update_modified=False)
        assert not runner.reconcile(fresh)["ok"]
        assert "_liked_by" in runner.reverse_delta(fresh)
        runner.rollback(fresh)
        assert frappe.db.get_value("Issue", fresh, "_liked_by") == before
    finally:
        frappe.db.rollback()
    return True
