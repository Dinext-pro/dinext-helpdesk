"""Expose the active HD assignment under its stable Issue URL and saved status filter."""
import frappe
from frappe.utils import getdate

from .mapping import VALUES
from .runner import JOURNAL, TICKET


def deadlines(read, readable_fields, filters, assigned):
    if not frappe.db.exists("DocType", JOURNAL) or not frappe.db.exists("DocType", TICKET):
        return
    if assigned:
        # Ignore stale source assignments even when the ticket is hidden.
        for key in frappe.get_all(JOURNAL, filters={"source_id": ["in", list(assigned)], "active": 1},
                                  pluck="source_id"):
            assigned.discard(key)
    if not frappe.has_permission(TICKET, "read"):
        return
    readable = set(readable_fields(TICKET))
    if not {"subject", "status"}.issubset(readable):
        return
    todos = frappe.get_all("ToDo", filters={"allocated_to": frappe.session.user, "reference_type": TICKET,
                           "status": "Open"}, fields=["reference_name", "date"], order_by="date desc")
    ids = {row.reference_name for row in todos if row.reference_name}
    if not ids:
        return
    dates = {row.reference_name: getdate(row.date) for row in todos if row.date}
    keys = {row.ticket_id: row.source_id for row in frappe.get_all(
        JOURNAL, filters={"active": 1, "ticket_id": ["in", list(ids)]}, fields=["source_id", "ticket_id"])}
    from .intake import INTAKE
    fresh = set()
    if frappe.db.exists("DocType", INTAKE):
        fresh = set(frappe.get_all(INTAKE, filters={"ticket_id": ["in", list(ids)],
                               "issue": ["is", "not set"]}, pluck="ticket_id"))
    if not keys and not fresh:
        return
    mapping = VALUES["status"][1]
    status = next(entry[3] for entry in filters if entry[1] == "status" and entry[2] == "in")
    allowed = [mapping[value] for value in status if value in mapping]
    if not allowed:
        return
    where = [[TICKET, "name", "in", sorted(set(keys) | fresh)], [TICKET, "status", "in", allowed]]
    fields = ["name", "subject"]
    if "resolution_by" in readable:
        fields.append("resolution_by")
    for row in read(TICKET, fields, where):
        name = str(row.name)
        sla = row.get("resolution_by") if "resolution_by" in readable else None
        due = dates.get(name) or (getdate(sla) if sla else None)
        if not due or not frappe.has_permission(TICKET, "read", doc=name):
            continue
        if name in keys and frappe.has_permission("Issue", "read", doc=keys[name]):
            yield {"doctype": "Issue", "name": keys[name], "label": row.subject or keys[name], "due": due}
        elif name in fresh and name not in keys:
            from helpdesk.utils import is_agent
            from .rules import target_path
            if url := target_path(name, is_agent()):
                yield {"doctype": TICKET, "name": name, "label": row.subject or name, "due": due, "url": url}
