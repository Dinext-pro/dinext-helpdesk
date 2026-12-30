"""Read-only document shares for transferred Issue owners without a Helpdesk role."""
import frappe

from .runner import TICKET


def expected(pair, marker):
    return dict(share_doctype=TICKET, share_name=str(pair.ticket_id), user=marker["user"],
                everyone=0, read=1, write=0, share=0, submit=0)


def bridge(pair, lock=False):
    marker = frappe.parse_json(pair.assignment_state or "{}").get("owner_bridge")
    if not marker:
        return None
    fields = expected(pair, marker)
    row = frappe.db.get_value("DocShare", marker["name"], list(fields), as_dict=True, for_update=lock)
    if row and dict(row) != fields:
        raise frappe.ValidationError("Review the read-only migration share")
    return marker["name"] if row else None


def grant(issue, pair):
    owner = issue.owner
    if (not owner or owner in ("Administrator", "Guest") or not frappe.db.get_value("User", owner, "enabled")
            or not frappe.has_permission("Issue", "read", doc=issue.name, user=owner)
            or frappe.has_permission(TICKET, "read", doc=pair.ticket_id, user=owner)):
        return
    marker = dict(name=frappe.generate_hash(length=16), user=owner)
    # No assignment, notification, or Helpdesk role is created.
    frappe.get_doc(doctype="DocShare", name=marker["name"], **expected(pair, marker)).db_insert()
    return marker


def revoke(pair):
    if name := bridge(pair, lock=True):
        frappe.db.delete("DocShare", {"name": name})
