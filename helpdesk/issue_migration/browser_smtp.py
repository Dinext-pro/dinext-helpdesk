"""Cypress agent workflow with one reply delivered to a loopback SMTP sink."""

from email.utils import parseaddr
import re

import frappe

from . import browser, runner


def check(key, port):
    browser.guard()
    if (
        not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key)
        or not 1024 <= port <= 65535
        or not frappe.conf.mute_emails
        or frappe.conf.get("dinext_issue_writer")
        or frappe.get_hooks("override_email_send")
    ):
        raise frappe.PermissionError


def sender(key):
    return f"mail-{key.lower()}@example.invalid"


def seed(port):
    browser.guard()
    if (not frappe.db.get_single_value("HD Settings", "enable_reply_email_via_agent")
            or frappe.db.get_single_value("HD Settings", "skip_email_workflow")
            or frappe.db.get_single_value("HD Settings", "instantly_send_email")):
        raise frappe.ValidationError("Expected enabled, queued Helpdesk replies")
    data = browser.seed(with_history=True)
    key = data["key"]
    check(key, port)
    runner.rollback(key)
    account = key + "-smtp"
    frappe.get_doc(doctype="Email Account", name=account, email_account_name=account,
                   email_id=sender(key), enable_outgoing=1, enable_incoming=0,
                   no_smtp_authentication=1, smtp_server="127.0.0.1", smtp_port=str(port),
                   use_tls=0, use_ssl_for_outgoing=0).db_insert()
    for suffix in ("-sent", "-reply"):
        frappe.db.set_value("Communication", key + suffix, "email_account", account)
    data["ticket"] = runner.apply(key)
    runner.move_links(key)
    runner.activate(key)
    browser.make_agent(key)
    browser.grant_task(key)
    frappe.get_doc(doctype="User Email", parent=data["owner"], parenttype="User",
                   parentfield="user_emails", email_account=account, email_id=sender(key)).db_insert()
    frappe.get_doc(doctype="Custom DocPerm", parent="Issue", parenttype="DocType",
                   parentfield="permissions", role="Migration " + key,
                   read=1, write=1, if_owner=1, permlevel=0).db_insert()
    frappe.clear_cache(doctype="Issue")
    data.update(sender=sender(key), account=account)
    return data


def send(key, port):
    check(key, port)
    ticket = frappe.db.get_value(runner.JOURNAL, {"source_id": key, "active": 1}, "ticket_id")
    recipient, _ = browser.users(key)
    account = key + "-smtp"
    if not ticket or not frappe.db.exists("Issue", {"name": key, "project": key, "owner": recipient}):
        raise frappe.PermissionError
    queues = frappe.get_all("Email Queue", filters={"reference_doctype": "HD Ticket", "reference_name": ticket},
                            pluck="name")
    if len(queues) != 1:
        raise frappe.ValidationError(f"Expected one synthetic outbound reply, found {len(queues)}")
    queue = frappe.get_doc("Email Queue", queues[0])
    communication = frappe.get_doc("Communication", queue.communication)
    if (queue.status != "Not Sent" or queue.email_account != account or parseaddr(queue.sender)[1] != sender(key)
            or [row.recipient for row in queue.recipients] != [recipient]
            or communication.reference_doctype != "HD Ticket" or communication.reference_name != str(ticket)
            or communication.in_reply_to != key + "-reply" or not communication.message_id):
        raise frappe.PermissionError
    smtp = queue.get_email_account(raise_error=True).get_smtp_server()
    if smtp.server != "127.0.0.1" or smtp.port != port or smtp.use_tls or smtp.use_ssl:
        raise frappe.PermissionError
    try:
        queue.send(smtp_server_instance=smtp, force_send=True)
    finally:
        smtp.quit()
    queue.reload()
    assert queue.status == "Sent" and all(row.status == "Sent" for row in queue.recipients)
    return dict(queue=queue.name, communication=communication.name, message_id=communication.message_id)


def reverse(key, port, receipt):
    check(key, port)
    queue = frappe.get_doc("Email Queue", receipt["queue"])
    target = frappe.db.get_value(runner.JOURNAL, {"source_id": key, "active": 1}, "ticket_id")
    if (not target or queue.communication != receipt["communication"] or queue.email_account != key + "-smtp"
            or queue.reference_doctype != "HD Ticket" or str(queue.reference_name) != str(target)
            or queue.status != "Sent"):
        raise frappe.PermissionError
    status, resolution, resolved_on = frappe.db.get_value(
        "HD Ticket", target, ["status", "resolution_details", "resolution_date"])
    assert status == "Resolved" and key + " confirmed resolution" in resolution and resolved_on
    owner, _ = browser.users(key)
    assert frappe.db.get_value("HD Ticket", target, "priority") == "Medium"
    assignment = frappe.db.get_value("ToDo", {
        "reference_type": "HD Ticket", "reference_name": target, "allocated_to": owner, "status": "Open",
    })
    note = frappe.db.get_value("Comment", {
        "reference_doctype": "HD Ticket", "reference_name": target, "owner": owner,
        "comment_type": "Comment", "content": ["like", "%" + key + " internal note%"],
    })
    task = frappe.db.get_value("Task", {
        "project": key, "issue": key, "owner": owner, "subject": key + " follow-up",
        "status": "Pending Review",
    })
    assert assignment and note and task
    runner.reverse_delta(key)
    runner.rollback(key)
    assert frappe.db.get_value("Issue", key, ["status", "resolution_details", "sla_resolution_date"]) == (
        status, resolution, resolved_on,
    )
    assert str(frappe.db.get_value("Issue", key, "custom_expected_resolution_date")) == "2030-02-04"
    assert frappe.db.get_value("Issue", key, "priority") == "Средний"
    assert frappe.db.get_value("ToDo", assignment, ["reference_type", "reference_name", "allocated_to"]) == (
        "Issue", key, owner,
    )
    assert frappe.db.get_value("Comment", note, ["reference_doctype", "reference_name"]) == ("Issue", key)
    assert frappe.db.get_value("Task", task, ["issue", "status"]) == (key, "Pending Review")
    queue.reload()
    assert (queue.status, queue.reference_doctype, queue.reference_name) == ("Sent", "Issue", key)
    restored = frappe.get_doc("Communication", queue.communication)
    assert (restored.reference_doctype, restored.reference_name, restored.in_reply_to) == (
        "Issue", key, key + "-reply",
    )
    assert restored.message_id == receipt["message_id"]
    return True


def cleanup(key, port):
    check(key, port)
    ticket = frappe.db.get_value(runner.JOURNAL, key, "ticket_id")
    references = [("Issue", key)]
    if ticket:
        references.append(("HD Ticket", ticket))
    for kind, name in references:
        filters = {"reference_doctype": kind, "reference_name": name}
        for queue in frappe.get_all("Email Queue", filters=filters, pluck="name"):
            frappe.db.delete("Email Queue Recipient", {"parent": queue, "parenttype": "Email Queue"})
            frappe.db.delete("Email Queue", {"name": queue, **filters})
        if kind == "HD Ticket":
            frappe.db.delete("Version", {"ref_doctype": kind, "docname": name})
        frappe.db.delete("Communication", {
            **filters, "name": ["not in", [key + "-sent", key + "-reply"]], "sent_or_received": "Sent",
        })
    browser.cleanup(key)
    owner, _ = browser.users(key)
    frappe.db.delete("ToDo", {"reference_type": "Issue", "reference_name": key, "allocated_to": owner})
    frappe.db.delete("Comment", {"reference_doctype": "Issue", "reference_name": key, "owner": owner})
    frappe.db.delete("User Email", {"parent": owner, "parenttype": "User", "email_account": key + "-smtp"})
    frappe.db.delete("Email Account", {"name": key + "-smtp", "email_id": sender(key)})
    return True
