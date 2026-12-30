"""Display the active ticket's type on readable virtual Task rows."""

from typing import Any

import frappe

from .mapping import restore_values
from .virtual_task import mirror_target


@frappe.whitelist()
def get_children(**kwargs: Any) -> list[dict]:
    from dinext_project_tasks_gantt.api import get_children as get_gantt_children

    rows = get_gantt_children(**kwargs)
    for row in rows:
        if not row.get("can_read") or row.get("task_type") != "Issue":
            continue
        target = mirror_target("Task", row["id"])
        if not target or target[0] != "HD Ticket":
            continue
        ticket = frappe.get_doc("HD Ticket", target[1])
        if frappe.has_permission("HD Ticket", "read", doc=ticket):
            ticket.apply_fieldlevel_read_permissions()
            if ticket.ticket_type:
                try:
                    row["task_type_label"] = restore_values({"ticket_type": ticket.ticket_type})["issue_type"]
                except KeyError:
                    row["task_type_label"] = ticket.ticket_type
    return rows
