"""D20: exclude registered imports while detecting drift in an independent ticket."""
import frappe

from . import runner
from .inventory import native_baseline
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    try:
        key = seed()
        target = frappe.new_doc("HD Ticket")
        target.subject = key
        target.generate_key()
        target.db_insert()
        note = frappe.get_doc(doctype="Comment", reference_doctype="HD Ticket",
                              reference_name=str(target.name), comment_type="Comment", content=key)
        note.db_insert()
        from .test_mail_history import queue
        delivery = queue(key + "-native", "HD Ticket", str(target.name))
        before = native_baseline()
        uid = runner.digest(str(target.name))
        assert uid in before["tickets"]
        runner.apply(key)
        assert native_baseline() == before
        frappe.db.set_value("Email Queue", delivery.name, "message", "changed", update_modified=False)
        assert native_baseline()["tickets"][uid] != before["tickets"][uid]
        frappe.db.set_value("Email Queue", delivery.name, "message", delivery.message, update_modified=False)
        frappe.db.set_value("Comment", note.name, "content", "changed", update_modified=False)
        assert native_baseline()["tickets"][uid] != before["tickets"][uid]
        frappe.db.set_value("Comment", note.name, "content", key, update_modified=False)
        runner.rollback(key)
        assert native_baseline() == before
    finally:
        frappe.db.rollback()
    return True
