"""Enforce migration write guards and project closure rules."""
from html import unescape

import frappe
from frappe import _

from .runner import JOURNAL


def pair_for(field, name, *, for_update=False):
    if not name or not frappe.db.exists("DocType", JOURNAL):
        return
    return frappe.db.get_value(JOURNAL, {field: name}, ["source_id", "active"], as_dict=True, for_update=for_update)


def guard_source(doc, method=None, *, for_update=False):
    if doc.is_new() and frappe.flags.in_web_form:
        from .portal import enabled
        if enabled():
            frappe.throw(_("Open the Helpdesk portal to submit your request."))
    if frappe.conf.get("dinext_issue_writer") in ("freeze", "helpdesk"):
        frappe.throw(_("Issue writing is suspended during the Helpdesk transition."))
    if doc.is_new():
        return
    pair = pair_for("source_id", doc.name, for_update=for_update)
    if pair and (pair.active or method == "on_trash"):
        frappe.throw(_("Open the corresponding Helpdesk ticket to change this request."))


def guard_source_rename(doc, method, old, new, merge=False):
    destination = frappe.utils.cstr(new).strip()
    keys = {old}
    if merge and destination:
        keys.add(destination)
    for key in sorted(keys):
        frappe.db.get_value("Issue", key, "name", for_update=True)
    guard_source(doc, "on_trash", for_update=True)
    if merge and pair_for("source_id", destination, for_update=True):
        frappe.throw(_("Open the corresponding Helpdesk ticket to change this request."))


def guard_delete(doc, method=None):
    if tracked(doc.name):
        frappe.throw(_("A transferred ticket must retain its original reference."))


def tracked(name):
    from .intake import INTAKE
    return bool(pair_for("ticket_id", str(name)) or
                (frappe.db.exists("DocType", INTAKE) and frappe.db.exists(INTAKE, str(name))))


def related_target(doc):
    if doc.doctype == "File":
        kind, name = doc.attached_to_doctype, doc.attached_to_name
        if kind in ("Communication", "Comment") and name:
            kind, name = frappe.db.get_value(kind, name, ["reference_doctype", "reference_name"]) or ("", "")
        return kind, name
    if doc.doctype == "DocShare":
        return doc.share_doctype, doc.share_name
    return doc.get("reference_doctype") or doc.get("reference_type"), doc.reference_name


def guard_related(doc, method=None):
    writer = frappe.conf.get("dinext_issue_writer")
    if not writer:
        return
    targets = [related_target(doc)]
    previous = doc.get_doc_before_save()
    if previous:
        original = related_target(previous)
        if original != targets[0]:
            targets.append(original)
    for kind, name in targets:
        if kind == "Issue" and writer in ("freeze", "helpdesk"):
            frappe.throw(_("Issue writing is suspended during the Helpdesk transition."))
        if kind == "HD Ticket" and writer in ("freeze", "issue") and tracked(name):
            frappe.throw(_("Writing to this Helpdesk ticket is suspended."))


def preserve_deadlines(doc):
    """A historical Issue must not acquire a fallback Helpdesk SLA on first reply."""
    pair = pair_for("ticket_id", str(doc.name))
    return bool(pair and pair.active and not doc.sla)


def check_conflicts(doc):
    # frappe.client.set_value reads a fresh document before applying a patch.
    # Compare the agent's original fields to the row locked by check_if_latest.
    previous = doc.__dict__.pop("__hd_previous", None)
    if previous is None:
        return
    saved = doc.get_doc_before_save()
    if not isinstance(previous, dict) or not saved:
        raise frappe.ValidationError(frappe._("Missing ticket revision"))
    from helpdesk.utils import is_agent
    if not is_agent() or not doc.has_permission("read"):
        raise frappe.PermissionError
    allowed = set(doc.meta.get_permitted_fieldnames(permission_type="read"))
    for field, expected in previous.items():
        if field not in allowed or not doc.meta.has_field(field) or isinstance(expected, (dict, list)):
            raise frappe.PermissionError
        current = saved.get(field)
        if current != expected and frappe.utils.cstr(current) != frappe.utils.cstr(expected):
            frappe.throw(_("The ticket changed while you were editing. Review the latest values and try again."),
                         frappe.TimestampMismatchError)


def guard_ticket_write(ticket):
    if frappe.conf.get("dinext_issue_writer") in ("freeze", "issue") and tracked(ticket):
        frappe.throw(_("Writing to this Helpdesk ticket is suspended."))


def validate_ticket(doc, method=None):
    if doc.is_new():
        return
    check_conflicts(doc)
    guard_ticket_write(doc.name)
    pair = pair_for("ticket_id", doc.name)
    if pair and not pair.active:
        frappe.throw(_("This ticket is pending migration checks."))
    if pair and doc.has_value_changed("resolution_details"):
        from .project import permits_resolution
        if not permits_resolution(doc, pair.source_id, "write"):
            raise frappe.PermissionError
    if doc.status not in ("Closed", "Resolved"):
        return
    if pair:
        project = frappe.db.get_value("Issue", pair.source_id, "project")
        filters = {"issue": pair.source_id}
        if frappe.get_meta("Task").has_field("custom_linked_issue"):
            virtual = frappe.get_all("Task", filters={"custom_linked_issue": pair.source_id, "type": "Issue"},
                                     pluck="name")
            if virtual:
                filters["parent_task"] = ["in", virtual]
    else:
        from .intake import native_task_entry
        from .virtual_task import direct_entry

        entry = native_task_entry(ticket=doc.name) or direct_entry(ticket=doc.name)
        if not entry or not entry.project:
            return
        project = entry.project
        filters = {"parent_task": entry.virtual_task} if entry.virtual_task else {}
    if not unescape(frappe.utils.strip_html(doc.resolution_details or "")).strip():
        frappe.throw(_("A resolution is required."))
    if project and frappe.db.get_value("Project", project, "is_active") == "No":
        frappe.throw(_("The project is inactive."))
    allowed = {"Completed", "Cancelled"}
    if doc.status == "Resolved":
        allowed.add("Pending Review")
    visited = set()
    while filters:
        tasks = frappe.get_all("Task", or_filters=filters, fields=["name", "status"])
        if any(task.status not in allowed for task in tasks):
            frappe.throw(_("Complete the linked tasks before closing this ticket."))
        remaining = {task.name for task in tasks} - visited
        if not remaining:
            return
        visited.update(remaining)
        filters = {"parent_task": ["in", list(remaining)]}
