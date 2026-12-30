"""Durable handoff between mailbox pull and Frappe's per-message transaction."""
from base64 import b64decode, b64encode
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import re

import frappe

from .intake import managed
from .runner import digest, operator

RECEIPT = "Dinext Mail Receipt"


def require_cutover_handler():
    if (frappe.conf.get("dinext_issue_inboxes")
            and frappe.get_hooks("hd_inbound_receipt") != [f"{__name__}.process"]):
        frappe.throw(frappe._("Managed Issue inboxes require a single Helpdesk receipt handler."))


def counts(account):
    operator()
    return dict(Counter(frappe.get_all(RECEIPT, filters={"email_account": account}, pluck="status")))


def audit(account):
    """Reconcile each accepted payload against its message without exporting mail."""
    operator()
    rows = frappe.get_all(RECEIPT, filters={"email_account": account},
                          fields=["name", "status", "communication"])
    states = Counter(row.status for row in rows)
    broken = 0
    for start in range(0, len(rows), 500):
        group = [r for r in rows[start:start + 500] if r.status == "Processed"]
        if not group:
            continue
        messages = frappe.get_all("Communication", filters={
            "email_account": account, "sent_or_received": "Received",
            "name": ["in", [r.communication for r in group]]}, fields=["name", "message_id"])
        keys = {m.name: digest([account, m.message_id]) for m in messages}
        broken += sum(keys.get(r.communication) != r.name for r in group)
    return dict(accepted=len(rows), processed=states["Processed"], pending=states["Pending"],
                review=states["Review"], inconsistent=broken,
                drained=not broken and len(rows) == states["Processed"])


def retry_failed(delivery_key):
    """Return an exhausted delivery to the poller after fixing the handler."""
    operator()
    if frappe.conf.get("dinext_issue_writer") != "freeze":
        frappe.throw("Freeze mail intake before retrying a failed delivery")
    row = frappe.get_doc(RECEIPT, delivery_key, for_update=True)
    if (row.status != "Review" or row.attempts < 5 or row.communication or not row.payload
            or not managed(frappe._dict(name=row.email_account))):
        frappe.throw("Only exhausted deliveries may be retried")
    if sha256(b64decode(row.payload, validate=True)).hexdigest() != row.payload_hash:
        frappe.throw("Inbound message integrity check failed")
    frappe.db.set_value(RECEIPT, row.name, {"attempts": 0, "status": "Pending"})


def require_drained():
    names = frappe.conf.get("dinext_issue_inboxes")
    if not isinstance(names, (list, tuple)) or not names:
        return
    for name in sorted(set(names)):
        frappe.db.get_value("Email Account", name, "name", for_update=True)
        if frappe.db.get_value(RECEIPT, {"email_account": name, "status": ["!=", "Processed"]},
                               "name", for_update=True):
            frappe.throw("Resolve unsettled inbound messages before rollback")


def record(account, mail):
    raw = mail.raw_message
    if isinstance(raw, str):
        raw = raw.encode()
    checksum = sha256(raw).hexdigest()
    key = digest([account.name, mail.message_id or checksum])
    prior = frappe.db.get_value(RECEIPT, key, "payload_hash", for_update=True)
    if prior == checksum:
        return
    review = bool(prior or not mail.message_id)
    if prior:
        # Keep both payload identities for an operator. A colliding Message-ID
        # must never replace the first accepted message or amend its BCC.
        key = digest([key, checksum])
        if frappe.db.exists(RECEIPT, key):
            return
    frappe.get_doc(doctype=RECEIPT, name=key, delivery_key=key, email_account=account.name,
                   payload=b64encode(raw).decode("ascii"), payload_hash=checksum,
                   uid=str(mail.uid), append_to=mail.append_to, attempts=0,
                   status="Review" if review else "Pending").db_insert()


def ready(mail):
    if not mail.in_reply_to and not mail.mail.get("References"):
        return True
    if mail.parent_communication() or mail.parent_email_queue():
        return True
    ids = re.findall(r"<([^<>]+)>", mail.mail.get("References") or "")
    if mail.in_reply_to:
        ids.append(mail.in_reply_to)
    keys = list({v for mid in ids for v in (mid, f"<{mid}>")})
    return bool(keys and any(frappe.db.exists(dt, {"message_id": ["in", keys]})
                             for dt in ("Email Queue", "Communication")))


@contextmanager
def capture(account, server, mails):
    """Persist a folder before its POP DELE or IMAP Seen acknowledgement."""
    if not managed(account) or frappe.conf.get("dinext_issue_writer") != "helpdesk":
        yield
        return
    acknowledge = server._post_retrieve_cleanup
    fetch = server.get_messages
    pending = []
    start = len(mails)

    def fetch_with_delivered_uids(*args, **kwargs):
        messages = fetch(*args, **kwargs)
        if messages and "uid_list" in messages:
            # Frappe returns the SEARCH results even when a FETCH yields no body.
            # Only the UIDs recorded by the fetch loop can be paired with MIME bytes.
            if len(pending) != len(messages.get("latest_messages", [])):
                frappe.throw("Incomplete mailbox fetch. No messages acknowledged")
            messages["uid_list"] = [uid for uid, _ in pending]
        return messages

    server._post_retrieve_cleanup = lambda uid, msg_num: pending.append((uid, msg_num))
    server.get_messages = fetch_with_delivered_uids
    try:
        yield
        if not pending and start == len(mails):
            return
        if len(pending) > len(server.latest_messages):
            frappe.throw("Incomplete mailbox fetch. No messages acknowledged")
        if not frappe.db.get_value("Email Account", account.name, "name", for_update=True):
            raise frappe.PermissionError
        for mail in mails[start:]:
            record(account, mail)
        frappe.db.commit()
    finally:
        server._post_retrieve_cleanup = acknowledge
        server.get_messages = fetch
    for uid, number in pending:
        acknowledge(uid, number)


def stage(account, mails):
    """Return only deliverable messages. A later pull also drains the backlog."""
    from helpdesk.overrides.email_account import CustomInboundMail
    if not managed(account) or frappe.conf.get("dinext_issue_writer") != "helpdesk":
        return None
    if not frappe.db.get_value("Email Account", account.name, "name", for_update=True):
        raise frappe.PermissionError
    for mail in mails:
        record(account, mail)
    pending = frappe.get_all(RECEIPT, filters={"email_account": account.name, "status": "Pending"},
                             pluck="name", order_by="creation asc, name asc")
    batch = []
    for name in pending:
        row = frappe.get_doc(RECEIPT, name)
        raw = b64decode(row.payload, validate=True)
        if sha256(raw).hexdigest() != row.payload_hash:
            frappe.throw("Inbound message integrity check failed")
        mail = CustomInboundMail(raw, account, uid=row.uid, append_to=row.append_to)
        if not ready(mail):
            continue
        if row.attempts >= 5:
            frappe.db.set_value(RECEIPT, name, "status", "Review")
            continue
        mail.flags.delivery_key = name
        frappe.db.set_value(RECEIPT, name, "attempts", row.attempts + 1)
        batch.append(mail)
        if len(batch) == 100:
            break
    return batch


def process(mail, handler):
    """The receipt is settled atomically with Communication and its attachments."""
    key = mail.flags.delivery_key
    account = mail.email_account
    if not managed(account) or frappe.conf.get("dinext_issue_writer") != "helpdesk":
        frappe.throw("Inbox owner changed before processing")
    frappe.db.get_value("Email Account", account.name, "name", for_update=True)
    row = frappe.db.get_value(RECEIPT, key, ["status", "payload_hash", "email_account"],
                              as_dict=True, for_update=True)
    if not row or row.email_account != account.name or row.payload_hash != sha256(mail.raw_message).hexdigest():
        raise frappe.PermissionError
    if row.status != "Pending":
        mail.flags.is_new_communication = False
        return None
    result = handler()
    if not result:
        frappe.throw("Missing communication after email delivery")
    frappe.db.set_value(RECEIPT, key, {"status": "Processed", "communication": result.name, "payload": None})
    return result
