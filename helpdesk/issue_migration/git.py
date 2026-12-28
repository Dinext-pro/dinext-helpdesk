"""Bind Git operations to a readable transferred Issue without changing its identity."""

import frappe

from .runner import JOURNAL, encode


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
    if doctype != "HD Ticket":
        return development_panel.get_panel(doctype, name)
    result = development_panel.get_panel(*work_item_identity(doctype, name))
    if not frappe.has_permission("HD Ticket", "write", doc=name):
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

    return create_branch(*work_item_identity(doctype, name, create=True), mapping_name, branch_template, base_branch)


def record_projection(target_doctype, target_name, summary=None):
    """Keep the Issue frozen while an integration publishes its derived Git summary."""
    if target_doctype != "Issue" or not frappe.db.exists("DocType", JOURNAL):
        return False
    pair = frappe.db.get_value(JOURNAL, {"source_id": target_name, "active": 1},
                               ["name", "assignment_state"], as_dict=True, for_update=True)
    if not pair:
        return False
    state = frappe.parse_json(pair.assignment_state) if pair.assignment_state else {}
    if not state.get("git_dirty"):
        state["git_dirty"] = True
        frappe.db.set_value(JOURNAL, pair.name, "assignment_state", encode(state), update_modified=False)
    return True
