"""Expose the active HD assignment under its stable Issue URL and saved status filter."""
import frappe
from frappe.utils import getdate

from helpdesk.utils import is_agent

from .access import readable_tickets
from .mapping import VALUES
from .runner import JOURNAL, TICKET
from .rules import target_path
from .virtual_task import PROJECT_FIELD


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
    ids = {str(row.reference_name) for row in todos if row.reference_name}
    if not ids:
        return
    dates = {str(row.reference_name): getdate(row.date) for row in todos if row.date}
    pairs = frappe.get_all(JOURNAL, filters={"ticket_id": ["in", list(ids)]},
                           fields=["source_id", "ticket_id", "active"])
    keys = {str(row.ticket_id): row.source_id for row in pairs if row.active}
    from .intake import INTAKE
    fresh = set()
    if frappe.db.exists("DocType", INTAKE):
        fresh = {str(name) for name in frappe.get_all(INTAKE, filters={"ticket_id": ["in", list(ids)],
                               "issue": ["is", "not set"]}, pluck="ticket_id")}
    untracked = ids - {str(row.ticket_id) for row in pairs} - fresh
    if untracked and PROJECT_FIELD in readable:
        fresh.update(str(name) for name in frappe.get_all(
            TICKET, filters={"name": ["in", sorted(untracked)], PROJECT_FIELD: ["is", "set"]}, pluck="name",
        ))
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
    eligible, due_dates = [], {}
    for row in read(TICKET, fields, where):
        name = str(row.name)
        sla = row.get("resolution_by") if "resolution_by" in readable else None
        if due := dates.get(name) or (getdate(sla) if sla else None):
            eligible.append(row)
            due_dates[name] = due
    agent = bool(fresh) and is_agent()
    for row in readable_tickets(eligible):
        name = str(row.name)
        due = due_dates[name]
        if name in keys and frappe.has_permission("Issue", "read", doc=keys[name]):
            yield {"doctype": "Issue", "name": keys[name], "label": row.subject or keys[name], "due": due}
        elif name in fresh and name not in keys:
            if url := target_path(name, agent):
                yield {"doctype": TICKET, "name": name, "label": row.subject or name, "due": due, "url": url}
