"""One daily closer for the Issue population, independent of native HD inactivity rules."""
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime
from frappe.utils.scheduler import is_scheduler_inactive

from .intake import INTAKE
from .runner import JOURNAL, TICKET

OLD_JOB = "erpnext.support.doctype.issue.issue.auto_close_tickets"
HD_JOB = "helpdesk.helpdesk.doctype.hd_ticket.hd_ticket.close_tickets_after_n_days"


def handover_ready():
    return (frappe.db.get_value("Scheduled Job Type", {"method": OLD_JOB}, "stopped") == 1
            and frappe.db.get_value("Scheduled Job Type", {"method": HD_JOB}, "stopped") == 0)


def close_replied(*, only_ticket=None):
    days = frappe.conf.get("dinext_issue_auto_close_days")
    if (frappe.conf.get("dinext_issue_writer") != "helpdesk" or type(days) is not int or days <= 0
            or is_scheduler_inactive(verbose=False)):
        return 0
    # Refuse an overlapping handover, including an unknown scheduler configuration.
    if not handover_ready():
        return 0
    cutoff = now_datetime() - timedelta(days=days)
    closed = 0
    for table, conditions in ((JOURNAL, {"active": 1}), (INTAKE, {"issue": ["is", "not set"]})):
        registry, ticket = frappe.qb.DocType(table), frappe.qb.DocType(TICKET)
        eligible = registry.active == 1 if table == JOURNAL else registry.issue.isnull() | (registry.issue == "")
        if only_ticket is not None:
            eligible &= registry.ticket_id == str(only_ticket)
        names = (frappe.qb.from_(registry).join(ticket).on(registry.ticket_id == ticket.name)
                 .select(registry.name, registry.ticket_id)
                 .where(eligible & (ticket.status == "Replied") & (ticket.modified < cutoff))
                 .orderby(registry.name)).run()
        for key, target in names:
            frappe.db.savepoint("close_replied_ticket")
            try:
                if not frappe.db.get_value(table, dict(conditions, name=key, ticket_id=target),
                                           "name", for_update=True):
                    continue
                doc = frappe.get_doc(TICKET, target, for_update=True)
                if doc.status != "Replied" or get_datetime(doc.modified) >= cutoff:
                    continue
                doc.status = "Closed"
                doc.save()
                doc.add_comment("Info", frappe._("Automatically closed after {0} days in Replied.").format(days))
                closed += 1
            except frappe.ValidationError as exc:
                frappe.db.rollback(save_point="close_replied_ticket")
                frappe.logger("dinext_projects").warning("Auto-close skipped HD Ticket %s: %s", target, exc)
    return closed
