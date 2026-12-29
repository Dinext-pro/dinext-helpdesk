"""Comment permission and lifecycle rules for HD Ticket.

Ticket comments are internal agent notes. Customers can read their own
tickets, so without these they would reach the comments on them too.
"""

import frappe
from frappe import _

from helpdesk.utils import is_admin, is_agent

MAX_PINNED_COMMENTS = 5
DESK_COMMENT_FIELDS = (
    "comments", "assignment_logs", "attachment_logs", "info_logs", "like_logs", "workflow_logs",
)


def before_insert(doc, method: str | None = None):
    """The insert path ignores permissions, so the write gate has to live here."""
    if doc.reference_doctype != "HD Ticket" or doc.comment_type != "Comment":
        return
    if not is_agent():
        frappe.throw(
            _("You are not permitted to add a comment"), frappe.PermissionError
        )


def validate(doc, method: str | None = None):
    """Caps pinned comments per ticket so the pinned bar stays readable."""
    if doc.reference_doctype != "HD Ticket" or not doc.is_pinned:
        return
    if not doc.has_value_changed("is_pinned"):
        return
    pinned = frappe.db.count(
        "Comment",
        {
            "reference_doctype": "HD Ticket",
            "reference_name": doc.reference_name,
            "is_pinned": 1,
            "name": ["!=", doc.name],
        },
    )
    if pinned >= MAX_PINNED_COMMENTS:
        frappe.throw(
            _("A ticket can have at most {0} pinned comments").format(
                MAX_PINNED_COMMENTS
            )
        )


def on_trash(doc, method: str | None = None):
    """Core only clears notifications by document, not by source."""
    if doc.reference_doctype != "HD Ticket":
        return
    frappe.db.delete(
        "Notification Log", {"source_doctype": "Comment", "source_name": doc.name}
    )


def has_permission(doc, ptype: str = "read", user: str | None = None) -> bool:
    user = user or frappe.session.user
    # only read: write/delete stay a role question, or no one but Administrator could moderate
    if ptype != "read":
        return True
    if doc.reference_doctype != "HD Ticket":
        return True
    if doc.comment_type in (
        "Assigned",
        "Assignment Completed",
    ) and "Customer" in frappe.get_roles(user):
        return False
    return can_see_ticket_comments(doc.reference_name, user)


def can_see_ticket_comments(ticket: str, user: str | None = None) -> bool:
    """Agents only, and only on a ticket they are allowed to read themselves."""
    user = user or frappe.session.user
    if is_admin(user):
        return True
    if not is_agent(user):
        return False
    return bool(frappe.has_permission("HD Ticket", "read", doc=ticket, user=user))


def filter_desk_notes(response, request=None):
    """Protect the Desk payload even when Comment XT supplies its timeline."""
    info = frappe.response.get("docinfo")
    if not info or info.get("doctype") != "HD Ticket" or response is None or not response.is_json:
        return

    try:
        if can_see_ticket_comments(str(info["name"])):
            return
        payload = response.get_json()
        for field in DESK_COMMENT_FIELDS:
            if field in payload["docinfo"]:
                payload["docinfo"][field] = []
        for doc in payload.get("docs") or []:
            if doc.get("doctype") == "HD Ticket":
                doc.pop("_comments", None)
        response.set_data(frappe.as_json(payload))
    except Exception:
        # Frappe logs failures in after-request hooks and still sends the response.
        response.status_code = 403
        response.set_data(b'{"exc_type":"PermissionError"}')
        raise


@frappe.whitelist()
def get_all_replies(reference_doctype: str, reference_name: str):
    """Apply Helpdesk's internal-note permissions at the external reply endpoint."""
    if "frappe_comment_xt" not in frappe.get_installed_apps():
        raise frappe.DoesNotExistError
    canonical_type = frappe.db.get_value("DocType", reference_doctype, "name") if reference_doctype else None
    if canonical_type == "HD Ticket" and not can_see_ticket_comments(reference_name):
        return {}

    endpoint = "frappe_comment_xt.overrides.whitelist.comment.get_all_replies"
    overrides = frappe.get_hooks("override_whitelisted_methods", {}).get(endpoint, [])
    handler = f"{__name__}.get_all_replies"
    if handler in overrides:
        # Delegate through the previously registered integration, if installed.
        overrides = overrides[:overrides.index(handler)]
    read_replies = frappe.get_attr(overrides[-1] if overrides else endpoint)
    return read_replies(reference_doctype, reference_name)
