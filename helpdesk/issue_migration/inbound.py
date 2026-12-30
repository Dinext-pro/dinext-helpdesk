"""Resolve pre-cutover email threads from the retained queue and transferred Communications."""
from email.utils import getaddresses
import re

import frappe

from .runner import JOURNAL, TICKET


def addresses(*values):
    return {address.strip().casefold() for _, address in getaddresses(
        [value.replace("\n", ",") for value in values if value]) if address}


def _pair(kind, name):
    from .intake import INTAKE
    if kind not in ("Issue", TICKET) or not name:
        return None
    field = "source_id" if kind == "Issue" else "ticket_id"
    pair = frappe.db.get_value(JOURNAL, {field: str(name)}, ["active", "source_id", "ticket_id"], as_dict=True)
    if not pair and kind == TICKET and frappe.db.exists("DocType", INTAKE):
        entry = frappe.db.get_value(INTAKE, str(name), ["ticket_id", "issue"], as_dict=True)
        if entry:
            return frappe._dict(active=not entry.issue, ticket_id=entry.ticket_id)
    return pair


def route(mail, reference):
    from .intake import INTAKE
    if not frappe.db.exists("DocType", JOURNAL) or not (frappe.db.exists(JOURNAL, {}) or
            (frappe.db.exists("DocType", INTAKE) and frappe.db.exists(INTAKE, {}))):
        return
    parent = mail.parent_communication()
    ids = re.findall(r"<([^<>]+)>", mail.mail.get("References") or "")
    if mail.in_reply_to:
        ids.append(mail.in_reply_to)
    # A site move can change the Message-ID domain. Do not require the current
    # hostname, and support both storage formats of historical envelope IDs.
    keys = {value for mid in ids for value in (mid, f"<{mid}>")}
    refs = set()
    messages = {}
    if keys:
        for kind in ("Email Queue", "Communication"):
            fields = ["reference_doctype", "reference_name", "message_id",
                      "communication" if kind == "Email Queue" else "name"]
            for row in frappe.get_all(kind, filters={"message_id": ["in", sorted(keys)]}, fields=fields):
                if row.reference_doctype in ("Issue", TICKET):
                    refs.add((row.reference_doctype, str(row.reference_name)))
                name = row.communication if kind == "Email Queue" else row.name
                if name:
                    messages.setdefault(row.message_id.strip("<>"), set()).add(name)
    if parent:
        refs.add((parent.reference_doctype, str(parent.reference_name)))
    if not parent:
        for mid in reversed(ids):
            candidates = messages.get(mid)
            if candidates and len(candidates) == 1:
                parent = frappe.get_doc("Communication", next(iter(candidates)))
                refs.add((parent.reference_doctype, str(parent.reference_name)))
                break
    if not refs and reference:
        refs.add((reference.doctype, str(reference.name)))
    pairs = {ref: _pair(*ref) for ref in refs}
    active = {p.ticket_id for p in pairs.values() if p and p.active}
    if not active:
        return
    if len(active) > 1 and parent and parent.reference_doctype == TICKET:
        # A legitimate reply can quote older IDs belonging to the pre-split ticket.
        # Only the unique direct parent may win, and only within its verified ancestry.
        direct = (mail.in_reply_to or (ids[-1] if ids else "")).strip("<>")
        if messages.get(direct) == {parent.name}:
            from .split import lineage
            if active <= lineage(str(parent.reference_name)):
                active = {str(parent.reference_name)}
    if len(active) != 1 or any(not p or not p.active for p in pairs.values()):
        frappe.throw("Ambiguous transferred mail thread", frappe.PermissionError)
    ticket = frappe.get_doc(TICKET, active.pop())
    allowed = addresses(ticket.raised_by)
    if parent:
        if parent.reference_doctype != TICKET or str(parent.reference_name) != str(ticket.name):
            raise frappe.PermissionError
        if parent.sent_or_received == "Sent":
            allowed.update(addresses(parent.recipients, parent.cc))
        else:
            allowed.update(addresses(parent.sender))
    if not mail.from_email or mail.from_email.casefold() not in allowed:
        frappe.throw("Sender is not a participant of this transferred thread", frappe.PermissionError)
    if parent:
        mail._parent_communication = parent
    mail.flags.transferred_ticket = str(ticket.name)
    return ticket


def check_delivery(mail, existing):
    """Check the sender before Frappe mutates the UID or BCC of a redelivery."""
    if not frappe.db.exists("DocType", JOURNAL):
        return existing
    # Resolve before _build_communication_doc reads the parent communication.
    if mail.in_reply_to or mail.mail.get("References"):
        mail.reference_document()
    ticket = mail.flags.transferred_ticket
    if existing and existing.reference_doctype == TICKET:
        pair = _pair(TICKET, existing.reference_name)
        if pair and pair.active:
            ticket = ticket or pair.ticket_id
    if not ticket:
        return existing
    from .intake import INTAKE
    if frappe.conf.get("dinext_issue_writer") in ("issue", "freeze"):
        frappe.throw("Ticket intake is suspended")
    if not frappe.db.get_value(JOURNAL, {"ticket_id": ticket, "active": 1}, "name", for_update=True) and not (
            frappe.db.exists("DocType", INTAKE) and frappe.db.get_value(
                INTAKE, {"ticket_id": ticket, "issue": ["is", "not set"]}, "name", for_update=True)):
        frappe.throw("Ticket ownership changed during email receipt")
    if not mail.message_id:
        frappe.throw("This reply needs a Message-ID for deduplication")
    current = frappe.db.get_value("Communication", {"message_id": mail.message_id,
                                   "email_account": mail.email_account.name, "sent_or_received": "Received"},
                                  ["name", "sender", "reference_doctype", "reference_name"],
                                  as_dict=True, for_update=True)
    if current:
        if (current.reference_doctype != TICKET or str(current.reference_name) != ticket
                or mail.from_email.casefold() not in addresses(current.sender)):
            raise frappe.PermissionError
        return frappe.get_doc("Communication", current.name, for_update=True)
    return existing


def reverse_responses(restored, baseline, data):
    """Retain Helpdesk-only response timestamps with the backing mail IDs."""
    prior = {item["row"]["name"] for item in baseline["links"] if item["doctype"] == "Communication"}
    added = [item["row"] for item in data["links"] if item["doctype"] == "Communication"
             and item["row"]["name"] not in prior and item["row"].get("communication_type") == "Communication"]
    if not restored.get("feedback") and restored.get("feedback_rating") == 0:
        # HD inserts a null rating. A normal Frappe save coerces it to zero.
        restored["feedback_rating"] = None
    result = {}
    for field, direction in (("last_customer_response", "Received"), ("last_agent_response", "Sent")):
        ids = sorted(row["name"] for row in added if row.get("sent_or_received") == direction)
        if restored.get(field) and ids:
            result[field] = {"at": restored[field], "communications": ids}
            restored[field] = None
    return result
