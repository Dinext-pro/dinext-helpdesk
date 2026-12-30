"""Keep saved portal layouts while resolving their assigned work through Helpdesk."""

import frappe

from .cards import enabled as migration_enabled
from .cabinet_widget import deadlines
from .virtual_task import has_project_tickets


DEADLINES_WIDGET = "project_deadlines"
DEADLINES_ASSET = "/assets/helpdesk/js/issue_migration/cabinet_deadlines.js"


def enabled():
    return "dinext_projects" in frappe.get_installed_apps() and (migration_enabled() or has_project_tickets())


def update(row, workspace):
    if (row.get("kind") == DEADLINES_WIDGET and not row.get("unavailable")
            and row.get("data") is not None and "options" in row and enabled()):
        options = frappe.parse_json(row["options"] or "{}")
        data = deadlines(workspace, options)
        if data is not None:
            if row.get("limit"):
                data["items"] = data["items"][:row["limit"]]
            row["data"] = data
    return row


@frappe.whitelist()
def get_dashboard(workspace: str, shared: int = 0, recent_routes: str | list | None = None,
                  patch: str | dict | None = None, reset: int = 0, include_records: int = 0,
                  include_source_settings: int = 0, include_published_content: int = 0):
    from dinext_common.dinext_dashboard.api import get_dashboard as original

    result = original(workspace, shared, recent_routes, patch, reset, include_records,
                      include_source_settings, include_published_content)
    types = result.get("types", {})
    widget = types.get(DEADLINES_WIDGET)
    if widget and enabled():
        result["types"] = {**types, DEADLINES_WIDGET: {**widget, "asset": DEADLINES_ASSET}}
    for row in result.get("widgets", []):
        update(row, workspace)
    return result


@frappe.whitelist()
def preview_widget(workspace: str, definition: str | dict, shared: int = 0,
                   recent_routes: str | list | None = None, include_source_settings: int = 0):
    from dinext_common.dinext_dashboard.api import preview_widget as original

    return update(original(workspace, definition, shared, recent_routes, include_source_settings), workspace)
