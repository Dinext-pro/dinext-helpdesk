"""Preserve Helpdesk ratings through the legacy Issue history."""

import frappe

from helpdesk.helpdesk.doctype.hd_ticket_feedback_option.hd_ticket_feedback_option import (
    HDTicketFeedbackOption,
)


FIELDS = ("feedback", "feedback_rating", "feedback_extra")


def values(ticket):
    return {field: ticket.get(field) for field in FIELDS}


def project(issue):
    versions = frappe.get_all(
        "Version",
        filters={"ref_doctype": "Issue", "docname": issue, "data": ["like", '%"dinext_helpdesk":%']},
        pluck="data",
        order_by="creation desc, name desc",
    )
    for data in versions:
        audit = frappe.parse_json(data).get("dinext_helpdesk", {})
        if "feedback" not in audit:
            continue
        projected = values(audit["feedback"])
        if option := projected["feedback"]:
            rating = frappe.db.get_value("HD Ticket Feedback Option", option, "rating")
            if rating != projected["feedback_rating"]:
                # The original label remains in history if the option changed or was removed.
                projected["feedback"] = None
        return projected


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
