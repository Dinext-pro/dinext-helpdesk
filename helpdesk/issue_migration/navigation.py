"""Install the Issue event handler without overwriting third-party scripts."""


import frappe


from .rules import legacy_key



def redirect_issue():
    """Handle a Desk bookmark before Desk boot. SPA changes use the form event."""
    request = frappe.local.request
    if request.method != "GET":
        return
    if frappe.session.user == "Guest":
        return
    key = legacy_key(request.path)
    portal = not key and request.path.split("/", 2)[1] in ("issues", "support-teaching")
    bookmark = request.path.removesuffix("/") in ("/helpdesk/my-tickets", "/helpdesk/my-tickets/new")
    task = request.path.removesuffix("/").removeprefix("/app/task/") if request.path.startswith("/app/task/") else None
    if task and "/" in task:
        task = None
    if not key and not task and not portal and not bookmark and not request.path.startswith(("/helpdesk/tickets/", "/helpdesk/my-tickets/")):
        return
    from werkzeug.exceptions import HTTPException
    from werkzeug.utils import redirect
    from .runner import destination

    if task:
        location = virtual_task_destination(task)
    elif portal:
        from .portal import destination as portal_destination
        location = portal_destination(request.path, request.args)
    elif bookmark:
        from .portal import restored_form
        location = restored_form(request.path, request.args)
    else:
        location = destination(key) if key else restored_issue(request.path)
    if location:
        response = redirect(location, code=302)
        response.headers["Cache-Control"] = "private, no-store"
        raise HTTPException(response=response)


@frappe.whitelist(methods=["POST"])
def virtual_task_destination(task: str):
    from .intake import INTAKE, native_task_entry
    from .rules import target_path

    if not isinstance(task, str) or not task or not frappe.db.exists("DocType", INTAKE):
        return
    from .virtual_task import direct_entry
    entry = native_task_entry(task=task) or direct_entry(task=task)
    if (entry and frappe.db.exists("Task", task) and frappe.db.exists("HD Ticket", entry.ticket_id)
            and frappe.has_permission("Task", "read", doc=task)
            and frappe.has_permission("HD Ticket", "read", doc=entry.ticket_id)):
        from helpdesk.utils import is_agent
        return target_path(entry.ticket_id, is_agent())


def restored_issue(path):
    from .intake import restored_issue as resolve
    return resolve(path)


def require_handler():
    from pathlib import Path

    script = "public/js/issue_migration/issue.js"
    handlers = frappe.get_hooks("doctype_js", app_name="helpdesk").get("Issue", [])
    if script not in handlers or not (Path(frappe.get_app_path("helpdesk")) / script).is_file():
        raise frappe.ValidationError("Install the Helpdesk navigation assets before activating an Issue")
