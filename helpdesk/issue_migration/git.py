"""Bind Git operations to a readable transferred Issue without changing its identity."""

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
        raise frappe.PermissionError
    issue = frappe.get_doc("Issue", key)
    issue.check_permission("read")
    if not issue.project or not frappe.has_permission("Project", "read", doc=issue.project):
        raise frappe.PermissionError
    if not development_panel._should_show_gitlab_tab(
        "Issue", issue, development_panel.get_mappings_for_project(issue.project)
    ):
        raise frappe.PermissionError
    return "Issue", key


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
