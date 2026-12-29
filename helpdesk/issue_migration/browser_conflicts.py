"""Second writer for Cypress. Only the exact synthetic ticket may be modified."""
import frappe

from . import browser, browser_split, runner


def seed():
    return browser_split.seed()


def edit(key):
    browser_split.check(key)
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    if not name or not frappe.db.exists("HD Ticket", {"name": name, "subject": key, "owner": browser.users(key)[0]}):
        raise frappe.PermissionError
    # No realtime notification. Emulate an update missed while the client is disconnected.
    frappe.db.set_value("HD Ticket", name, "subject", key + " concurrent")
    return True


def add_activity(key, phase):
    browser_split.check(key)
    if phase not in ("offline", "live"):
        raise frappe.ValidationError("Unexpected activity phase")
    offline = phase == "offline"
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    expected = key + (" final" if offline else " after disconnect")
    if not name or not frappe.db.exists("HD Ticket", {"name": name, "subject": expected,
                                                     "owner": browser.users(key)[0]}):
        raise frappe.PermissionError
    if offline:
        frappe.db.set_value("HD Ticket", name, "subject", key + " after disconnect")
    comment = frappe.get_doc(doctype="Comment", name=f"{key}-{phase}", reference_doctype="HD Ticket",
                             reference_name=name, comment_type="Comment", content=f"{key} {phase} note")
    comment.db_insert()
    if not offline:
        comment.notify_change("add")
    return True


def mention(key):
    browser_split.check(key)
    if not frappe.conf.mute_emails:
        raise frappe.PermissionError
    owner, _ = browser.users(key)
    ticket = frappe.get_doc("HD Ticket", frappe.db.get_value(runner.JOURNAL, key, "ticket_id"))
    if ticket.owner != owner or ticket.subject != key + " final":
        raise frappe.PermissionError
    content = (f'{key} mention <span class="mention" data-type="mention" '
               f'data-id="{owner}" data-label="{owner}">@{owner}</span>')
    frappe.db.set_value("User", owner, "allowed_in_mentions", 1)
    previous = frappe.flags.in_test
    try:
        frappe.flags.in_test = True
        return ticket.new_comment(content)
    finally:
        frappe.flags.in_test = previous


def mention_status(key, comment):
    browser_split.check(key)
    owner, _ = browser.users(key)
    rows = frappe.get_all("Notification Log", filters={
        "for_user": owner, "type": "Mention", "source_doctype": "Comment", "source_name": comment,
        "document_type": "HD Ticket", "document_name": frappe.db.get_value(runner.JOURNAL, key, "ticket_id"),
    }, pluck="read")
    return [int(read) for read in rows]


def add_offline_file_and_assignment(key):
    from frappe.desk.form.assign_to import add
    from frappe.utils.file_manager import save_file

    browser_split.check(key)
    if not frappe.conf.mute_emails:
        raise frappe.PermissionError
    add_activity(key, "offline")
    owner, _ = browser.users(key)
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    file = save_file(key + "-offline.txt", key.encode(), "Comment", key + "-offline", is_private=1)
    add({"assign_to": [owner], "doctype": "HD Ticket", "name": name,
         "description": key + " offline assignment", "notify": False})
    return {"url": file.file_url, "filename": file.file_name}


def cleanup(key):
    browser_split.check(key)
    name = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    if name:
        owner, _ = browser.users(key)
        if not frappe.db.exists("HD Ticket", {"name": name, "owner": owner}):
            raise frappe.PermissionError
        for file in frappe.get_all("File", filters={"attached_to_doctype": "Comment",
                "attached_to_name": key + "-offline", "is_private": 1}, pluck="name"):
            frappe.delete_doc("File", file, ignore_permissions=True, delete_permanently=True)
        assignment = {"reference_type": "HD Ticket", "reference_name": name,
                      "allocated_to": owner, "description": key + " offline assignment"}
        if frappe.db.exists("ToDo", assignment):
            from frappe.desk.form.assign_to import remove

            remove("HD Ticket", name, owner)
            frappe.db.delete("ToDo", assignment)
        frappe.db.delete("Notification Log", {"document_type": "HD Ticket", "document_name": name, "for_user": owner})
        frappe.db.delete("Comment", {"reference_doctype": "HD Ticket", "reference_name": name,
                                     "content": ["like", key + " mention %"]})
        frappe.db.delete("Comment", {"reference_doctype": "HD Ticket", "reference_name": name,
                                     "comment_type": ["in", ["Assigned", "Assignment Completed"]]})
        frappe.db.delete("Comment", {"name": ["in", [key + "-offline", key + "-live"]],
                                     "reference_doctype": "HD Ticket", "reference_name": name})
        runner.reverse_delta(key)
        runner.rollback(key)
        frappe.db.delete("Version", {"ref_doctype": "HD Ticket", "docname": name})
        frappe.db.delete("Version", {"ref_doctype": "Issue", "docname": key})
    return browser.cleanup(key)
