import frappe
from frappe import _
from frappe.desk.doctype.bulk_update.bulk_update import submit_cancel_or_update_docs
from frappe.utils.background_jobs import get_job

from helpdesk.utils import agent_only, is_admin

_TICKET_BULK_ACTION = "frappe.desk.doctype.bulk_update.bulk_update._bulk_action"


@frappe.whitelist(methods=["POST"])
@agent_only
def bulk_edit(ticket_ids: list[str], data: dict):
    ticket_ids = list(dict.fromkeys(ticket_ids))
    if not ticket_ids or len(data) != 1:
        frappe.throw(_("Select tickets and a field to update."))
    if len(ticket_ids) > 500:
        frappe.throw(_("Bulk operations only support up to 500 documents."))
    if len(ticket_ids) < 20:
        failed = submit_cancel_or_update_docs("HD Ticket", ticket_ids, "update", data)
        return {"failed": failed}

    job_id = frappe.generate_hash(length=24)
    frappe.enqueue(
        _TICKET_BULK_ACTION, queue="short", timeout=1000,
        job_id=job_id,
        doctype="HD Ticket", docnames=ticket_ids, action="update", data=data,
    )
    return {"job_id": job_id}


@frappe.whitelist(methods=["GET"])
@agent_only
def bulk_edit_result(job_id: str):
    job = get_job(job_id)
    if not job:
        raise frappe.DoesNotExistError
    params = job.kwargs
    if (params.get("site") != frappe.local.site or params.get("user") != frappe.session.user
            or params.get("method") != _TICKET_BULK_ACTION
            or params.get("kwargs", {}).get("doctype") != "HD Ticket"
            or params.get("kwargs", {}).get("action") != "update"):
        raise frappe.PermissionError
    state = job.get_status()
    if state == "finished":
        failed = job.return_value()
        if isinstance(failed, list):
            return {"state": "finished", "failed": failed}
    if state in ("queued", "deferred", "scheduled", "started"):
        return {"state": "pending"}
    return {"state": "failed"}


@frappe.whitelist()
def timesheet_reminder(ticket: str):
    providers = frappe.get_hooks("hd_ticket_timesheet_reminder")
    if not providers:
        return
    doc = frappe.get_doc("HD Ticket", ticket)
    doc.check_permission("read")
    for provider in providers:
        summary = frappe.get_attr(provider)(doc)
        if summary:
            return summary


@frappe.whitelist()
@agent_only
def project_context(ticket: str):
    providers = frappe.get_hooks("hd_ticket_project_context")
    if not providers:
        return
    doc = frappe.get_doc("HD Ticket", ticket)
    doc.check_permission("read")
    for provider in providers:
        result = frappe.get_attr(provider)(doc)
        if result:
            return result


@frappe.whitelist()
@agent_only
def bulk_reply(ticket_ids: list, message: str, attachments: list | None = None):

    if not ticket_ids:
        return

    # dedupe but keep the order the agent picked. set() orders by hash, which varies
    # per process, and duplicates would attach the same file to a ticket twice
    ticket_ids = list(dict.fromkeys(ticket_ids))

    # Check every ticket before writing anything, so one ticket the agent cannot
    # reply to does not leave the rest of the batch half done
    tickets = []
    for ticket_id in ticket_ids:
        frappe.has_permission("HD Ticket", "write", doc=ticket_id, throw=True)
        tickets.append(frappe.get_doc("HD Ticket", ticket_id))

    link_attachments_to_tickets(attachments, ticket_ids)

    for doc in tickets:
        try:
            doc.reply_via_agent(
                message, to=doc.raised_by, attachments=attachments or []
            )
        except Exception as e:
            frappe.log_error(
                title=f"Bulk reply failed for ticket {doc.name}",
                message=str(e),
            )


def link_attachments_to_tickets(attachments: list | None, ticket_ids: list):
    if not attachments:
        return
    if not ticket_ids:
        return

    # only one attachment is created, but does not refer to any doctype/docname until now. Link it to all the tickets in context.
    # Done because, FileUploader only handles for one file, and cant upload to multiple doctypes/docnames at the same time.
    for a in attachments:
        file_doc = frappe.get_doc("File", a)
        file_doc.attached_to_doctype = "HD Ticket"
        file_doc.attached_to_name = ticket_ids[0]
        file_doc.save()

    for ticket_id in ticket_ids[1:]:
        for a in attachments:
            file_doc = frappe.get_doc("File", a)
            new_file_doc = frappe.copy_doc(file_doc)
            new_file_doc.attached_to_name = ticket_id
            new_file_doc.save()


def assign_ticket_to_agent(ticket_id, agent_id=None):
    if not ticket_id:
        return

    ticket_doc = frappe.get_doc("HD Ticket", ticket_id)

    if not agent_id:
        # assign to self
        agent_id = frappe.session.user

    if not frappe.db.exists("HD Agent", agent_id):
        frappe.throw(_("Tickets can only be assigned to agents"))

    ticket_doc.assign_agent(agent_id)
    return ticket_doc


@frappe.whitelist()
def delete_ticket(name: str):
    if not is_admin():
        frappe.throw(
            msg=_("Only administrators can delete tickets."),
            title=_("Not Allowed"),
            exc=frappe.PermissionError,
        )
    frappe.delete_doc("HD Ticket", name, force=True, ignore_permissions=True)
