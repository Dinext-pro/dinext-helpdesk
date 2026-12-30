"""Agent context and hourly deadlines for tickets in the Issue transition."""
import frappe
from frappe import _
from frappe.utils import get_datetime, getdate, now_datetime
from frappe.utils.html_utils import sanitize_html

from .intake import INTAKE
from .rules import overdue
from .runner import JOURNAL, encode
from .access import source_access

PLANNING = {"custom_expected_resolution_date", "custom_story_point", "custom_include"}
JOURNAL_FIELDS = ["name", "ticket_id", "source_id", "overdue", "assignment_state"]
INTAKE_FIELDS = ["name", "ticket_id", "archive"]


def timesheet_reminder(ticket):
    if ("dinext_timesheets" not in frappe.get_installed_apps()
            or not frappe.has_permission("User Timesheet", "read")
            or not frappe.db.exists(JOURNAL, {"ticket_id": str(ticket.name), "active": 1})):
        return
    from dinext_timesheets.deadlines import get_my_overdue_summary

    summary = get_my_overdue_summary()
    if summary["value"]:
        return summary


def planning(ticket_id):
    state = frappe.db.get_value(JOURNAL, {"ticket_id": str(ticket_id), "active": 1}, "assignment_state")
    if state is None:
        from .intake import native_task_entry
        entry = native_task_entry(ticket=ticket_id)
        if not entry:
            from .virtual_task import NATIVE_PLANNING, direct_entry
            if direct_entry(ticket=ticket_id):
                fields = {source: field for source, field in NATIVE_PLANNING.items()
                          if frappe.get_meta("HD Ticket").has_field(field)}
                values = frappe.db.get_value("HD Ticket", ticket_id, list(fields.values()), as_dict=True)
                return {source: values[field] for source, field in fields.items()}
        state = entry.archive if entry else None
    return (frappe.parse_json(state) if state else {}).get("planning", {})


def update_planning(ticket, values):
    from .lifecycle import guard_ticket_write
    from .virtual_task import NATIVE_PLANNING, direct_entry

    ticket.check_permission("write")
    guard_ticket_write(ticket.name)
    if not set(values) <= PLANNING:
        raise frappe.PermissionError
    if native := direct_entry(ticket=ticket.name):
        if (not native.virtual_task or not frappe.has_permission("Project", "read", doc=native.project)
                or not frappe.has_permission("Task", "write", doc=native.virtual_task)):
            raise frappe.PermissionError
        fields = {NATIVE_PLANNING[key]: value for key, value in values.items()
                  if ticket.meta.has_field(NATIVE_PLANNING[key])}
        if fields:
            frappe.db.set_value("HD Ticket", ticket.name, fields, update_modified=False)
            ticket.update(fields)
        return
    if "custom_expected_resolution_date" in values:
        ticket = frappe.get_doc("HD Ticket", ticket.name, for_update=True)
    pair = frappe.db.get_value(JOURNAL, {"ticket_id": str(ticket.name), "active": 1},
                               ["name", "source_id", "assignment_state"], as_dict=True, for_update=True)
    if not pair:
        from .intake import native_task_entry
        entry = native_task_entry(ticket=ticket.name, lock=True)
        if (not entry or not entry.virtual_task or not entry.project
                or not frappe.has_permission("Project", "read", doc=entry.project)
                or not frappe.has_permission("Task", "write", doc=entry.virtual_task)):
            raise frappe.PermissionError
        state = frappe.parse_json(entry.archive or "{}")
        state.setdefault("planning", {}).update(values)
        frappe.db.set_value(INTAKE, entry.name, "archive", frappe.as_json(state), update_modified=False)
        if "custom_expected_resolution_date" in values:
            refresh_ticket(ticket)
        return
    issue = frappe.get_doc("Issue", pair.source_id)
    if not source_access(issue.name, ticket.name, frappe.session.user, "write"):
        raise frappe.PermissionError
    if not set(values).issubset(issue.meta.get_permitted_fieldnames(permission_type="write")):
        raise frappe.PermissionError
    from .assignment import initial
    state = frappe.parse_json(pair.assignment_state) if pair.assignment_state else initial(issue)
    before = state.get("planning", {}).copy()
    state.setdefault("planning", {}).update(values)
    frappe.db.set_value(JOURNAL, pair.name, "assignment_state", frappe.as_json(state), update_modified=False)
    if "custom_expected_resolution_date" in values:
        sync_dates(issue, before, state["planning"], ticket.opening_date, ticket.opening_date)
        refresh_ticket(ticket)


def sync_dates(issue, prior, current, old_start, new_start):
    if "project_workload_assignment" not in frappe.get_installed_apps():
        return
    from project_workload_assignment.pwa_dates.issue_sync import sync_issue_dates_to_pwa

    issue.load_doc_before_save()
    previous = issue.get_doc_before_save()
    previous.update(prior)
    previous.opening_date = old_start
    issue.update(current)
    issue.opening_date = new_start
    sync_issue_dates_to_pwa(issue)


def refresh_ticket(doc, method=None):
    if not frappe.db.exists("DocType", JOURNAL):
        return
    ticket = str(doc.name)
    pair = frappe.db.get_value(JOURNAL, {"ticket_id": ticket, "active": 1}, JOURNAL_FIELDS,
                               as_dict=True, for_update=True)
    if not pair:
        if frappe.db.exists("DocType", INTAKE):
            entry = frappe.db.get_value(INTAKE, {"ticket_id": ticket, "issue": ["is", "not set"]},
                                        INTAKE_FIELDS, as_dict=True, for_update=True)
            if entry:
                save_overdue(INTAKE, entry, doc, now_datetime())
        return
    save_overdue(JOURNAL, pair, doc, now_datetime())
    previous = doc.get_doc_before_save()
    if previous and previous.opening_date != doc.opening_date:
        planned = frappe.parse_json(pair.assignment_state or "{}").get("planning", {})
        sync_dates(frappe.get_doc("Issue", pair.source_id), planned, planned,
                   previous.opening_date, doc.opening_date)


def editable_context(ticket):
    from helpdesk.utils import is_agent
    if not is_agent():
        raise frappe.PermissionError
    doc = frappe.get_doc("HD Ticket", ticket, for_update=True)
    doc.check_permission("read")
    doc.check_permission("write")
    current = context(doc)
    if not current:
        raise frappe.PermissionError
    return doc, current


@frappe.whitelist(methods=["POST"])
def set_work_field(ticket: str, field: str, value: str, previous: str):
    doc, current = editable_context(ticket)
    if field == "custom_story_point" and current.get("can_edit_story"):
        old = current.get("story_points") or ""
        if value and value not in current["story_options"]:
            raise frappe.ValidationError(frappe._("Unknown or unavailable story point"))
        accepted = value or None
    elif field == "custom_include" and current.get("can_edit_include"):
        old = str(current["include"])
        if value not in ("0", "1"):
            raise frappe.ValidationError(frappe._("Expected a checkbox value"))
        accepted = int(value)
    else:
        raise frappe.PermissionError
    if old != previous:
        raise frappe.ValidationError(frappe._("Reload the ticket before changing the project fields"))
    update_planning(doc, {field: accepted})
    sync_virtual_planning(doc, current.get("issue"))
    return context(doc)


@frappe.whitelist(methods=["POST"])
def set_expected_date(ticket: str, expected: str, previous: str):
    doc, current = editable_context(ticket)
    if not current.get("can_edit_date"):
        raise frappe.PermissionError
    if str(current.get("expected") or "") != previous:
        raise frappe.ValidationError(frappe._("Reload the ticket before changing the expected date"))
    from datetime import date
    try:
        value = date.fromisoformat(expected).isoformat() if expected else None
    except ValueError:
        raise frappe.ValidationError(frappe._("Invalid expected resolution date")) from None
    update_planning(doc, {"custom_expected_resolution_date": value})
    sync_virtual_planning(doc, current.get("issue"))
    return context(doc)


def sync_virtual_planning(ticket, issue):
    if "dinext_project_tasks_gantt" not in frappe.get_installed_apps():
        return
    from .intake import native_task_entry
    from .virtual_task import direct_entry, ticket_changed
    if issue:
        linked = frappe.db.exists("Task", {"custom_linked_issue": issue, "type": "Issue"})
    else:
        entry = native_task_entry(ticket=ticket.name) or direct_entry(ticket=ticket.name)
        linked = entry and entry.virtual_task
    if linked:
        ticket_changed(ticket)


def calculate(ticket, expected, previous, now):
    deadline = ticket.resolution_by
    return int(overdue(ticket.status, previous, get_datetime(deadline) if deadline else None,
                       getdate(expected) if expected else None, now))


def expected_date(pair):
    planned = frappe.parse_json(pair.assignment_state or "{}").get("planning", {})
    if "custom_expected_resolution_date" in planned:
        return planned["custom_expected_resolution_date"]
    return frappe.db.get_value("Issue", pair.source_id, "custom_expected_resolution_date")


def native_overdue(ticket, state, now):
    expected = state.get("planning", {}).get("custom_expected_resolution_date")
    return calculate(ticket, expected, bool(state.get("overdue")), now)


def overdue_change(table, entry, ticket, now):
    if table == JOURNAL:
        value = calculate(ticket, expected_date(entry), entry.overdue, now)
        if value != entry.overdue:
            return {"overdue": value}
    else:
        state = frappe.parse_json(entry.archive or "{}")
        value = native_overdue(ticket, state, now)
        if value != bool(state.get("overdue")):
            state["overdue"] = value
            return {"archive": encode(state)}


def save_overdue(table, entry, ticket, now):
    if changes := overdue_change(table, entry, ticket, now):
        frappe.db.set_value(table, entry.name, changes, update_modified=False)


def refresh_deadlines():
    now = now_datetime()
    ticket_fields = ["status", "resolution_by"]
    for table, scope, fields in ((JOURNAL, {"active": 1}, JOURNAL_FIELDS),
                                 (INTAKE, {"issue": ["is", "not set"]}, INTAKE_FIELDS)):
        if not frappe.db.exists("DocType", table):
            continue
        for entry in frappe.get_all(table, filters=scope, fields=fields):
            ticket = frappe.db.get_value("HD Ticket", entry.ticket_id, ticket_fields, as_dict=True)
            if not ticket or not overdue_change(table, entry, ticket, now):
                continue

            # Use the ticket-save lock order and leave busy records to the next refresh.
            ticket = frappe.db.get_value("HD Ticket", entry.ticket_id, ticket_fields, as_dict=True,
                                         for_update=True, skip_locked=True)
            if not ticket:
                continue
            current = frappe.db.get_value(table, {**scope, "name": entry.name, "ticket_id": entry.ticket_id},
                                          fields, as_dict=True, for_update=True, skip_locked=True)
            if current:
                save_overdue(table, current, ticket, now)


def can_read_project(project):
    return bool(project and frappe.db.exists("Project", project)
                and frappe.has_permission("Project", "read", doc=project))


def can_create_task(ticket, issue):
    from helpdesk.utils import is_agent

    return bool(frappe.conf.get("dinext_issue_writer") in (None, "", "helpdesk")
                and is_agent() and ticket.status != "Closed"
                and frappe.has_permission("Task", "create")
                and ticket.has_permission("read") and issue.has_permission("read")
                and (not issue.project or can_read_project(issue.project)))


def virtual_workload_task(ticket, issue=None, *, entry=None):
    from helpdesk.utils import is_agent

    project = issue.project if issue else entry.project
    if ("project_workload_assignment" not in frappe.get_installed_apps()
            or frappe.conf.get("dinext_issue_writer") not in (None, "", "helpdesk")
            or not is_agent() or ticket.status == "Closed" or not ticket.has_permission("write")
            or frappe.get_cached_value("User", frappe.session.user, "user_type") != "System User"
            or not can_read_project(project)
            or not frappe.has_permission("Project Workload Assignment", "read")
            or not frappe.has_permission("Task", "read")
            or not frappe.get_meta("Task").has_field("custom_linked_issue")):
        return
    filters = {"project": project, "type": "Issue"}
    if issue:
        filters["custom_linked_issue"] = issue.name
    elif entry.virtual_task:
        filters["name"] = entry.virtual_task
    else:
        return
    tasks = frappe.get_list(
        "Task", filters=filters,
        fields=["name", "project", "exp_start_date", "exp_end_date"], limit=1, order_by="name asc")
    return tasks[0] if tasks else None


@frappe.whitelist(methods=["POST"])
def workload_task_from_ticket(ticket: str):
    pair = frappe.db.get_value(JOURNAL, {"active": 1, "ticket_id": ticket}, "source_id")
    if pair and not source_access(pair, ticket, frappe.session.user):
        raise frappe.PermissionError
    target = frappe.get_doc("HD Ticket", ticket)
    target.check_permission("read")
    target.check_permission("write")
    if pair:
        return virtual_workload_task(target, frappe.get_doc("Issue", pair))
    from .intake import native_task_entry
    from .virtual_task import direct_entry
    if entry := native_task_entry(ticket=ticket) or direct_entry(ticket=ticket):
        return virtual_workload_task(target, entry=entry)
    raise frappe.PermissionError


@frappe.whitelist(methods=["POST"])
def task_draft(source_name: str):
    """Open an ordinary unsaved Task in Desk with the current HD values."""
    from erpnext.support.doctype.issue.issue import make_task
    from .mapping import restore_values
    from .portal_edit import restore_description

    pair = frappe.db.get_value(JOURNAL, {"active": 1, "ticket_id": source_name},
                               ["source_id", "assignment_state"], as_dict=True)
    if not pair or not source_access(pair.source_id, source_name, frappe.session.user):
        raise frappe.PermissionError
    ticket = frappe.get_doc("HD Ticket", source_name)
    issue = frappe.get_doc("Issue", pair.source_id)
    if not can_create_task(ticket, issue):
        raise frappe.PermissionError
    # Keep ERPNext's document and permissions checks. Do not copy Issue-only
    # planning, assignments, SLA or virtual-task fields to the new task.
    mapped = make_task(issue.name)
    task = frappe.new_doc("Task")
    task.issue = mapped.issue
    task.project = mapped.project
    if task.issue != issue.name or task.project != issue.project:
        frappe.throw(frappe._("Unexpected Issue to Task mapping"))
    ticket.apply_fieldlevel_read_permissions()
    task.subject = ticket.subject
    task.description = ticket.description
    if "description" in ticket.meta.get_permitted_fieldnames(permission_type="read"):
        restore_description(task, frappe.parse_json(pair.assignment_state or "{}"))
    try:
        restore_values({"priority": ticket.priority})
    except KeyError:
        pass
    else:
        if ticket.priority in (task.meta.get_field("priority").options or "").splitlines():
            task.priority = ticket.priority
    task.check_permission("create")
    return task


def form_details(data, ticket, company=None):
    if not ticket.has_permission("read"):
        return
    allowed = set(ticket.meta.get_permitted_fieldnames(permission_type="read"))
    reference = {}
    for field, doctype in (("contact", "Contact"), ("email_account", "Email Account")):
        if (field in allowed and (name := ticket.get(field)) and frappe.db.exists(doctype, name)
                and frappe.has_permission(doctype, "read", doc=name)):
            reference[field] = name
    if company and frappe.db.exists("Company", company) and frappe.has_permission("Company", "read", doc=company):
        reference["company"] = company
    if reference:
        data["reference"] = reference
    response = {}
    for field in ("first_responded_on", "first_response_time", "avg_response_time", "resolution_date",
                  "resolution_time", "user_resolution_time"):
        if field in allowed and ticket.get(field) is not None:
            response[field] = ticket.get(field)
    if response:
        data["response_resolution"] = response


def permits_resolution(ticket, source, action):
    field = "resolution_details"
    if field not in ticket.meta.get_permitted_fieldnames(permission_type=action):
        return False
    if not source:
        return True
    return (source_access(source, ticket.name, frappe.session.user, action)
            and field in frappe.get_meta("Issue").get_permitted_fieldnames(permission_type=action))


def describe_resolution(data, ticket, source=None):
    if not permits_resolution(ticket, source, "read"):
        return
    data["resolution"] = {
        "value": sanitize_html(ticket.resolution_details or "", always_sanitize=True),
        "revision": str(ticket.modified),
        "editable": ticket.has_permission("write") and permits_resolution(ticket, source, "write"),
    }


def describe_native_plan(details, ticket, entry, planned):
    from helpdesk.utils import is_agent

    details["can_plan_workload"] = bool(virtual_workload_task(ticket, entry=entry))
    if not (is_agent() and ticket.has_permission("write") and
            frappe.has_permission("Task", "write", doc=entry.virtual_task)):
        return
    details.update(expected=planned.get("custom_expected_resolution_date"),
                   include=int(bool(planned.get("custom_include"))),
                   story_points=planned.get("custom_story_point"),
                   can_edit_date=True, can_edit_include=True)
    if frappe.db.exists("DocType", "Story Point") and frappe.has_permission("Story Point", "read"):
        details.update(can_edit_story=True, story_options=frappe.get_list(
            "Story Point", pluck="name", order_by="name", limit_page_length=0))


@frappe.whitelist(methods=["POST"])
def set_resolution(ticket: str, value: str, revision: str):
    doc, current = editable_context(ticket)
    resolution = current.get("resolution")
    if not resolution or not resolution["editable"]:
        raise frappe.PermissionError
    if revision != resolution["revision"]:
        frappe.throw(_("The ticket changed while you were editing. Review the latest values and try again."),
                     frappe.TimestampMismatchError)
    doc.resolution_details = sanitize_html(value, always_sanitize=True)
    doc.save()
    return context(doc)


def context(ticket):
    from .internal import describe as service_details
    from .git import show_panel
    if not frappe.db.exists("DocType", JOURNAL):
        return
    pair = frappe.db.get_value(JOURNAL, {"active": 1, "ticket_id": str(ticket.name)},
                                ["source_id", "overdue", "assignment_state"], as_dict=True)
    if not pair:
        if frappe.db.exists("DocType", INTAKE) and ticket.has_permission("read"):
            entry = frappe.db.get_value(INTAKE, {"ticket_id": str(ticket.name), "issue": ["is", "not set"]},
                                        ["project", "archive"], as_dict=True)
            if not entry:
                from .virtual_task import can_link, direct_entry
                native = direct_entry(ticket=ticket.name)
                details = {"can_link_project": can_link(ticket)}
                if native and can_read_project(native.project):
                    details["project"] = native.project
                    if show_panel(ticket.name):
                        details["git"] = True
                    if native.virtual_task and frappe.has_permission("Task", "read", doc=native.virtual_task):
                        task = frappe.get_doc("Task", native.virtual_task)
                        details["tasks"] = [{"name": task.name, "subject": task.subject, "status": task.status}]
                        planned = planning(ticket.name)
                        details["overdue"] = native_overdue(ticket, {"planning": planned}, now_datetime())
                        describe_native_plan(details, ticket, native, planned)
                if native:
                    describe_resolution(details, ticket)
                return details
            project = entry.project
            state = frappe.parse_json(entry.archive or "{}")
            details = {"overdue": native_overdue(ticket, state, now_datetime())}
            if can_read_project(project):
                details["project"] = project
                if show_panel(ticket.name):
                    details["git"] = True
                from .intake import native_task_entry
                if (native := native_task_entry(ticket=ticket.name)) and native.virtual_task:
                    describe_native_plan(details, ticket, native, state.get("planning", {}))
            if info := service_details(ticket):
                details["internal_service"] = info
            if assignment := state.get("assignment"):
                details.update(groups=assignment["groups"], is_new=assignment["is_new"])
            form_details(details, ticket)
            describe_resolution(details, ticket)
            return details or None
        return
    if not source_access(pair.source_id, ticket.name, frappe.session.user):
        return
    issue = frappe.get_doc("Issue", pair.source_id)
    from .estimates import describe, overlay
    from . import issue_details
    allow_task = can_create_task(ticket, issue)
    state = frappe.parse_json(pair.assignment_state) if pair.assignment_state else {}
    issue.update(state.get("planning", {}))
    overlay(issue, state)
    issue_details.overlay(issue, state)
    issue.apply_fieldlevel_read_permissions()
    expected = issue.get("custom_expected_resolution_date")
    data = dict(issue=issue.name, expected=expected, can_create_task=allow_task,
                overdue=calculate(ticket, expected, pair.overdue, now_datetime()))
    data["can_plan_workload"] = bool(virtual_workload_task(ticket, issue))
    if info := service_details(ticket, issue):
        data["internal_service"] = info
    writable = set()
    if ticket.has_permission("write") and source_access(issue.name, ticket.name, frappe.session.user, "write"):
        writable = (set(issue.meta.get_permitted_fieldnames(permission_type="write"))
                    & set(issue.meta.get_permitted_fieldnames(permission_type="read")))
        writable = {f for f in writable & PLANNING if not issue.meta.get_field(f).read_only}
    data["can_edit_date"] = "custom_expected_resolution_date" in writable
    data["can_edit_include"] = "custom_include" in writable
    if issue.get("custom_include") is not None:
        data["include"] = int(bool(frappe.utils.cint(issue.custom_include)))
    data["can_edit_story"] = bool("custom_story_point" in writable and frappe.has_permission("Story Point", "read"))
    if data["can_edit_story"]:
        data["story_options"] = frappe.get_list("Story Point", pluck="name", order_by="name", limit_page_length=0)
    readable_project = can_read_project(issue.project)
    if readable_project and show_panel(ticket.name):
        data["git"] = True
    data["story_points"] = issue.get("custom_story_point")
    issue_details.describe(data, issue, ticket, state)
    if pair.assignment_state:
        if issue.get("custom_z_user_group") is not None:
            data["groups"] = state["groups"]
        if issue.get("custom_is_new") is not None:
            data["is_new"] = state["is_new"]
    if readable_project:
        data["project"] = issue.project
        project = frappe.get_doc("Project", issue.project)
        project.apply_fieldlevel_read_permissions()
        data["roles"] = sorted({row.pt_role for row in project.get("custom_ts_details") or [] if row.pt_role})
        describe(data, issue, ticket, state)
    if frappe.has_permission("Task", "read"):
        data["tasks"] = frappe.get_list("Task", filters={"issue": issue.name},
                                        fields=["name", "subject", "status"], limit_page_length=0)
    form_details(data, ticket, issue.get("company"))
    describe_resolution(data, ticket, issue.name)
    return data
