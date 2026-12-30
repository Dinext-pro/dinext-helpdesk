"""Preserve Helpdesk ratings and email feedback receipts through rollback."""

import frappe

from helpdesk.helpdesk.doctype.hd_ticket_feedback_option.hd_ticket_feedback_option import (
    HDTicketFeedbackOption,
)


FIELDS = ("feedback", "feedback_rating", "feedback_extra")
EMAIL_FEEDBACK = "HD Email Feedback"


def values(ticket):
    return {field: ticket.get(field) for field in FIELDS}


def snapshot(issue):
    versions = frappe.get_all(
        "Version",
        filters={"ref_doctype": "Issue", "docname": issue, "data": ["like", '%"dinext_helpdesk":%']},
        pluck="data",
        order_by="creation desc, name desc",
    )
    result = {}
    receipts = set()
    for data in versions:
        audit = frappe.parse_json(data).get("dinext_helpdesk", {})
        receipts.update(audit.get("email_feedback_receipts", ()))
        if "feedback" not in audit or "feedback" in result:
            continue
        projected = values(audit["feedback"])
        if option := projected["feedback"]:
            rating = frappe.db.get_value("HD Ticket Feedback Option", option, "rating")
            if rating != projected["feedback_rating"]:
                # The original label remains in history if the option changed or was removed.
                projected["feedback"] = None
        result["feedback"] = projected
    if receipts:
        result["email_feedback_receipts"] = sorted(receipts)
    return result


def detach_email_receipts(ticket, known=()):
    """Keep the original receipt and key while its ticket is absent."""
    receipts = frappe.db.get_values(
        EMAIL_FEEDBACK, {"ticket": str(ticket.name)}, ["name", "key"],
        as_dict=True, for_update=True, order_by="name asc",
    )
    names = {receipt.name for receipt in receipts}
    known = set(known)
    if known - names or any(
        not receipt.key or (receipt.name not in known and receipt.key != ticket.key)
        for receipt in receipts
    ):
        raise frappe.LinkExistsError("The ticket's email feedback references could not be verified")
    for receipt in receipts:
        frappe.db.set_value(EMAIL_FEEDBACK, receipt.name, "ticket", None, update_modified=False)
    return sorted(names - known)


def restore_email_receipts(names, ticket):
    if not names:
        return
    receipts = frappe.db.get_values(
        EMAIL_FEEDBACK, {"name": ["in", names]}, ["name", "key", "ticket"],
        as_dict=True, for_update=True, order_by="name asc",
    )
    if len(receipts) != len(names) or any(
        not receipt.key or (receipt.ticket and str(receipt.ticket) != str(ticket))
        for receipt in receipts
    ):
        raise frappe.LinkExistsError("The Issue's email feedback receipts could not be restored")
    for receipt in receipts:
        if not receipt.ticket:
            frappe.db.set_value(EMAIL_FEEDBACK, receipt.name, "ticket", str(ticket), update_modified=False)


def email_receipts_linked(names, ticket):
    return not names or frappe.db.count(
        EMAIL_FEEDBACK, {"name": ["in", names], "ticket": str(ticket), "key": ["is", "set"]},
    ) == len(names)


def reverse(restored, original):
    current = values(restored)
    previous = values(original)
    if current == previous or not (any(current.values()) or any(previous.values())):
        return None
    rating = current["feedback_rating"]
    if rating and rating not in HDTicketFeedbackOption.allowed_ratings:
        raise frappe.ValidationError("Invalid Helpdesk feedback rating")
    if current["feedback"] and not rating:
        raise frappe.ValidationError("Missing Helpdesk feedback rating")
    restored.update(previous)
    return current
