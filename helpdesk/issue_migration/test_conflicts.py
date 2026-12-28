"""T11. Two readers submit independent and conflicting edits through the real Desk API."""
import frappe

from . import browser, runner
from .test_split import prepare


def run():
    browser.guard()
    from frappe.client import set_value
    flags = {k: frappe.flags.get(k) for k in ("mute_emails", "initial_sync", "in_test")}
    try:
        frappe.flags.update(mute_emails=True, initial_sync=True, in_test=True)
        data = prepare()
        name, key = data["ticket"], data["key"]
        old = frappe.get_doc("HD Ticket", name)
        frappe.set_user(data["owner"])
        set_value("HD Ticket", name, {"subject": key + " agent", "__hd_previous": {"subject": old.subject}})
        frappe.set_user("Administrator")
        todo = frappe.get_doc(doctype="ToDo", name=key, allocated_to=data["owner"], status="Open",
                              description=key, reference_type="HD Ticket", reference_name=name)
        todo.db_insert()
        todo.update_in_reference()
        frappe.get_doc(doctype="File", name=key, file_name=key, file_url="/private/files/" + key,
                       attached_to_doctype="HD Ticket", attached_to_name=name, is_private=1).db_insert()
        set_value("HD Ticket", name, {"priority": "Medium", "__hd_previous": {"priority": old.priority}})
        try:
            set_value("HD Ticket", name, {"subject": key + " stale", "priority": "Low",
                      "__hd_previous": {"subject": old.subject, "priority": "Medium"}})
        except frappe.TimestampMismatchError:
            pass
        else:
            raise AssertionError("The second agent overwrote the subject")
        saved = frappe.get_doc("HD Ticket", name)
        assert saved.subject == key + " agent" and saved.priority == "Medium"
        assert frappe.db.get_value("ToDo", key, "reference_name") == name
        assert frappe.db.get_value("File", key, "attached_to_name") == name
        assert frappe.db.get_value("Issue", key, "subject") == old.subject
        assert runner.destination(key)
    finally:
        frappe.set_user("Administrator")
        frappe.flags.update(flags)
        frappe.db.rollback()
        frappe.clear_cache(doctype="Issue")
    return True
