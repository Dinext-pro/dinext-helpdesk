"""T33/T35: use the actual MIME parser and store a reply to an old outbound message."""
from email.message import EmailMessage

import frappe

from . import browser, runner
from .test_site import seed


def incoming(account, key, sender, parent, suffix="reply", references=False, files=False):
    from helpdesk.overrides.email_account import CustomInboundMail
    message = EmailMessage()
    message["From"] = sender
    message["To"] = account.email_id
    message["Subject"] = "Re: " + key
    message["Message-ID"] = f"<{key}-{suffix}@example.invalid>"
    if references:
        message["References"] = f"<unknown@example.invalid> <{parent}>"
    else:
        message["In-Reply-To"] = f"<{parent}>"
    message.set_content("<p>" + key + " response</p>" + ('<img src="cid:logo">' if files else ''), subtype="html")
    if files:
        message.add_related(key.encode(), maintype="application", subtype="octet-stream",
                            cid="<logo>", filename=key + "-logo.bin")
        message.add_attachment((key + "-attached").encode(), maintype="application", subtype="octet-stream",
                               filename=key + "-attached.bin")
    return CustomInboundMail(message.as_bytes(), account, uid=7)


def run():
    browser.guard()
    muted = frappe.flags.mute_emails
    frappe.flags.mute_emails = True
    try:
        key = seed()
        address = key.lower() + "@example.invalid"
        account = frappe.get_doc(doctype="Email Account", name=key, email_id=address, append_to="HD Ticket",
                                 enable_incoming=0, enable_outgoing=0, use_imap=0, enable_auto_reply=0)
        account.db_insert()
        parent = key + "@" + frappe.local.site
        alt = "other-" + address
        requester = "migration@example.invalid"
        frappe.get_doc(doctype="Communication", name=key, reference_doctype="Issue", reference_name=key,
                       communication_type="Communication", communication_medium="Email", sent_or_received="Sent",
                       sender=address, recipients=requester, cc=alt, content="original", subject=key).db_insert()
        frappe.get_doc(doctype="Email Queue", name=key, reference_doctype="Issue", reference_name=key,
                       status="Sent", communication=key, message_id=parent, sender=address, message=key).db_insert()
        legacy = key + "@previous.example.invalid"
        frappe.get_doc(doctype="Email Queue", name=key + "-legacy", reference_doctype="Issue", reference_name=key,
                       status="Sent", communication=key, message_id="<" + legacy + ">", sender=address, message=key).db_insert()
        mail = incoming(account, key, requester, parent)
        assert mail.reference_document().doctype == "Issue"
        frappe.db.set_value("Issue", key, dict(service_level_agreement_creation="2030-01-01 08:00:00",
                            response_by="2030-01-01 09:00:00", sla_resolution_by="2030-01-02 13:00:00"))
        ticket = runner.apply(key)
        runner.move_links(key)
        runner.activate(key)
        mail = incoming(account, key, requester, parent, files=True)
        target = mail.reference_document()
        assert target.doctype == "HD Ticket" and str(target.name) == ticket, target.doctype
        assert incoming(account, key, alt, parent, references=True).reference_document().name == target.name
        assert incoming(account, key, alt, legacy, references=True).reference_document().name == target.name
        try:
            incoming(account, key, "stranger@example.invalid", parent).reference_document()
        except frappe.PermissionError:
            pass
        else:
            raise AssertionError("Unrelated sender accepted")
        before = frappe.get_doc("HD Ticket", ticket).as_dict()
        assert str(before.response_by) == "2030-01-01 09:00:00"
        assert str(before.resolution_by) == "2030-01-02 13:00:00"
        assert str(before.service_level_agreement_creation) == "2030-01-01 08:00:00"
        first = mail.process()
        assert first.reference_doctype == "HD Ticket" and str(first.reference_name) == ticket
        assert first.in_reply_to == key and "response" in first.content
        def attachments():
            return frappe.get_all("File", filters={"attached_to_doctype": "Communication",
                                  "attached_to_name": first.name}, fields=["name", "is_private", "file_url"])
        saved = attachments()
        assert len(saved) == 2 and all(f.is_private for f in saved)
        assert "cid:logo" not in first.content and any(f.file_url in first.content for f in saved)
        duplicate = incoming(account, key, requester, parent, files=True)
        assert duplicate.process().name == first.name and not duplicate.flags.is_new_communication
        assert frappe.db.count("Communication", {"message_id": first.message_id}) == 1
        assert attachments() == saved
        try:
            incoming(account, key, "stranger@example.invalid", parent).process()
        except frappe.PermissionError:
            pass
        else:
            raise AssertionError("Duplicate Message-ID allowed a different sender")
        after = frappe.get_doc("HD Ticket", ticket).as_dict()
        for field in ("sla", "response_by", "resolution_by", "service_level_agreement_creation"):
            assert before[field] == after[field], field
        runner.reverse_delta(key)
        runner.rollback(key)
        audit = frappe.parse_json(frappe.db.get_value("Version", {"ref_doctype": "Issue", "docname": key}, "data"))
        response = audit["dinext_helpdesk"]["responses"]["last_customer_response"]
        assert response["at"] == str(after.last_customer_response) and response["communications"] == [first.name]
        assert frappe.db.get_value("Communication", first.name, ["reference_doctype", "reference_name"]) == ("Issue", key)
        assert attachments() == saved
        assert incoming(account, key, requester, parent).reference_document().doctype == "Issue"
    finally:
        frappe.flags.mute_emails = muted
        frappe.db.rollback()
    return True
