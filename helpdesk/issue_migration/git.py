"""Bind Git operations to migrated Issues and native project tickets."""

import frappe

from .runner import JOURNAL, encode


DEFERRED = "Dinext Deferred Git Summary"


def branch_writable(doctype, name):
    writer = frappe.conf.get("dinext_issue_writer")
    if doctype == "HD Ticket":
        return writer not in ("freeze", "issue")
    if doctype == "Issue":
        if writer == "freeze":
            return False
        if writer in ("issue", "helpdesk"):
            transferred = bool(frappe.db.exists(JOURNAL, {"source_id": name, "active": 1}))
            return transferred == (writer == "helpdesk")
    return True


def native_context(name, *, permission=None):
    """Provide project and type for an independent or newly registered ticket."""
    from .intake import native_task_entry
    from .mapping import restore_values
    from .virtual_task import direct_entry

    if (not frappe.db.exists("DocType", JOURNAL)
            or frappe.db.exists(JOURNAL, {"ticket_id": str(name)})):
        return
    entry = native_task_entry(ticket=name) or direct_entry(ticket=name)
    if not entry or not entry.project or not frappe.db.exists("Project", entry.project):
        return
    ticket = frappe.db.get_value("HD Ticket", name, ["subject", "status", "ticket_type", "modified"], as_dict=True)
    if not ticket:
        return
    if permission:
        from helpdesk.utils import is_agent

        if (not is_agent() or not frappe.has_permission("HD Ticket", permission, doc=name)
                or not frappe.has_permission("Project", "read", doc=entry.project)
                or (permission == "write" and not branch_writable("HD Ticket", name))):
            raise frappe.PermissionError
    try:
        issue_type = restore_values({"ticket_type": ticket.ticket_type})["issue_type"]
    except KeyError:
        issue_type = ticket.ticket_type
    return dict(subject=ticket.subject, status=ticket.status, modified=ticket.modified,
                project=entry.project, issue_type=issue_type)


def work_item_identity(doctype: str, name: str, *, create=False):
    if doctype == "Issue":
        ticket_id = frappe.db.get_value(JOURNAL, {"source_id": name, "active": 1}, "ticket_id")
        if not ticket_id:
            return doctype, name
        doctype, name = "HD Ticket", ticket_id
    if doctype != "HD Ticket":
        return doctype, name

    from helpdesk.utils import is_agent
    from dinext_git.api import development_panel

    if not is_agent():
        raise frappe.PermissionError
    ticket = frappe.get_doc("HD Ticket", name)
    ticket.check_permission("write" if create else "read")
    key = frappe.db.get_value(JOURNAL, {"ticket_id": str(name), "active": 1}, "source_id")
    if not key:
        provider = getattr(development_panel, "ticket_context", None)
        details = provider(str(name), permission="write" if create else "read") if provider else None
        if not details or not development_panel._should_show_gitlab_tab(
            "HD Ticket", details, development_panel.get_mappings_for_project(details["project"])
        ):
            raise frappe.PermissionError
        return "HD Ticket", str(name)
    issue = frappe.get_doc("Issue", key)
    issue.check_permission("read")
    if not issue.project or not frappe.has_permission("Project", "read", doc=issue.project):
        raise frappe.PermissionError
    if not development_panel._should_show_gitlab_tab(
        "Issue", issue, development_panel.get_mappings_for_project(issue.project)
    ):
        raise frappe.PermissionError
    return "Issue", key


def show_panel(ticket):
    if "dinext_git" in frappe.get_installed_apps():
        try:
            work_item_identity("HD Ticket", ticket)
        except frappe.PermissionError:
            return False
        return True
    return False


@frappe.whitelist()
def get_panel(doctype: str, name: str):
    from dinext_git.api import development_panel

    if doctype == "Issue" and frappe.db.exists(JOURNAL, {"source_id": name, "active": 1}):
        return {"show_gitlab_tab": False}
    identity = work_item_identity(doctype, name) if doctype == "HD Ticket" else (doctype, name)
    result = development_panel.get_panel(*identity)
    if not branch_writable(doctype, name) or (
        doctype == "HD Ticket" and not frappe.has_permission("HD Ticket", "write", doc=name)
    ):
        result.update(can_create_branch=False, branch_preview=None, available_base_branches=[])
    return result


@frappe.whitelist()
def options(doctype: str, name: str, mapping_name: str | None = None):
    from dinext_git.services.gitlab.branch_actions import get_branch_dialog_options

    return get_branch_dialog_options(*work_item_identity(doctype, name, create=True), mapping_name)


@frappe.whitelist()
def preview(doctype: str, name: str, mapping_name: str | None = None,
            branch_template: str | None = None, base_branch: str | None = None):
    from dinext_git.services.gitlab.branch_actions import preview_branch

    return preview_branch(*work_item_identity(doctype, name, create=True), mapping_name, branch_template, base_branch)


@frappe.whitelist(methods=["POST"])
def create(doctype: str, name: str, mapping_name: str | None = None,
           branch_template: str | None = None, base_branch: str | None = None):
    from dinext_git.services.gitlab.branch_actions import create_branch

    if not branch_writable(doctype, name):
        message = ("Writing to this Helpdesk ticket is suspended." if doctype == "HD Ticket"
                   else "Issue writing is suspended during the Helpdesk transition.")
        frappe.throw(frappe._(message))
    return create_branch(*work_item_identity(doctype, name, create=True), mapping_name, branch_template, base_branch)


def restore_native_links(ticket, issue):
    """Keep the branch key and artifact identities after reversing a new ticket."""
    doctype = "Development Artifact Link"
    if "dinext_git" not in frappe.get_installed_apps() or not frappe.db.exists("DocType", doctype):
        return
    links = frappe.get_all(doctype, filters={"target_doctype": "HD Ticket", "target_name": ticket},
                           fields=["name", "artifact", "link_source", "extracted_key", "is_primary"])
    if not links:
        return

    from dinext_git.services.gitlab.helpdesk import ticket_key
    from dinext_git.services.gitlab.matcher import resolve_key
    from dinext_git.services.gitlab.projector import update_work_item_summary
    from dinext_git.services.gitlab.store import build_artifact_link_payload

    key = ticket_key(ticket)
    if (target := resolve_key(key)) and (target["doctype"], str(target["name"])) != ("HD Ticket", str(ticket)):
        frappe.throw(frappe._("Development key {0} is already assigned to another work item.").format(key))
    frappe.get_doc(doctype="Development Key Alias", alias_value=key, alias_type="Dinext Key",
                   target_doctype="Issue", target_name=issue, enabled=1).insert(ignore_permissions=True)
    for link in links:
        values = build_artifact_link_payload(
            artifact=link.artifact, target_doctype="Issue", target_name=issue,
            link_source=link.link_source, extracted_key=link.extracted_key, is_primary=link.is_primary,
        )
        frappe.db.set_value(doctype, link.name, values, update_modified=False)
    update_work_item_summary("Issue", issue)


def record_projection(target_doctype, target_name, summary=None):
    """Keep accepted Git artifacts separate from a paused Issue projection."""
    if target_doctype != "Issue" or not frappe.db.exists("DocType", JOURNAL):
        return False
    if not frappe.db.get_value("Issue", target_name, "name", for_update=True):
        return False
    pair = frappe.db.get_value(JOURNAL, {"source_id": target_name, "active": 1},
                               ["name", "assignment_state"], as_dict=True, for_update=True)
    deferred_exists = frappe.db.exists("DocType", DEFERRED)
    if not pair:
        if frappe.conf.get("dinext_issue_writer") in ("freeze", "helpdesk"):
            # The Git app has already stored the artifacts. Track the Issue once
            # so the current summary can be rebuilt when a writer owns it.
            frappe.get_doc(doctype=DEFERRED, name=target_name, issue=target_name).db_insert(ignore_if_duplicate=True)
            return True
        if deferred_exists:
            frappe.db.delete(DEFERRED, {"name": target_name})
        return False
    state = frappe.parse_json(pair.assignment_state) if pair.assignment_state else {}
    if not state.get("git_dirty"):
        state["git_dirty"] = True
        frappe.db.set_value(JOURNAL, pair.name, "assignment_state", encode(state), update_modified=False)
    if deferred_exists:
        frappe.db.delete(DEFERRED, {"name": target_name})
    return True


def adopt_deferred(key):
    if frappe.db.exists("DocType", DEFERRED) and frappe.db.get_value(DEFERRED, key, "name", for_update=True):
        record_projection("Issue", key)


def drain_deferred():
    """Refresh deferred summaries after Issue resumes writes."""
    if (frappe.conf.get("dinext_issue_writer") in ("freeze", "helpdesk")
        or "dinext_git" not in frappe.get_installed_apps() or not frappe.db.exists("DocType", DEFERRED)):
        return 0
    from dinext_git.services.gitlab.projector import update_work_item_summary

    count = 0
    for key in frappe.get_all(DEFERRED, pluck="name", order_by="creation asc", limit=100):
        issue = frappe.db.get_value("Issue", key, "name", for_update=True)
        if not frappe.db.get_value(DEFERRED, key, "name", for_update=True):
            continue
        if issue:
            update_work_item_summary("Issue", key)
        else:
            frappe.db.delete(DEFERRED, {"name": key})
        count += 1
    return count
