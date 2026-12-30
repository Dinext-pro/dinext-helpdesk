"""Route transferred virtual tasks through HD Ticket validation, preserving their Issue key."""
import frappe

from .runner import JOURNAL


PROJECT_FIELD = "dinext_project"
TASK_FIELD = "dinext_virtual_task"
NATIVE_PLANNING = {
    "custom_expected_resolution_date": "dinext_expected_resolution_date",
    "custom_story_point": "dinext_story_point",
    "custom_include": "dinext_include",
}


def link_fields():
    if not frappe.db.exists("DocType", "Project") or not frappe.db.exists("DocType", "Task"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    fields = [
        {"fieldname": PROJECT_FIELD, "label": "Project", "fieldtype": "Link", "options": "Project",
         "insert_after": "reference_tab", "permlevel": 8, "no_copy": 1},
        {"fieldname": TASK_FIELD, "label": "Virtual Task", "fieldtype": "Link", "options": "Task",
         "insert_after": PROJECT_FIELD, "permlevel": 8, "read_only": 1, "no_copy": 1, "unique": 1},
        {"fieldname": NATIVE_PLANNING["custom_expected_resolution_date"], "label": "Expected Resolution Date",
         "fieldtype": "Date", "insert_after": TASK_FIELD, "permlevel": 8},
        {"fieldname": NATIVE_PLANNING["custom_include"], "label": "Include in Timesheets",
         "fieldtype": "Check", "insert_after": TASK_FIELD, "permlevel": 8},
    ]
    if frappe.db.exists("DocType", "Story Point"):
        fields.append({"fieldname": NATIVE_PLANNING["custom_story_point"], "label": "Story Points",
                       "fieldtype": "Link", "options": "Story Point", "insert_after": TASK_FIELD, "permlevel": 8})
    create_custom_fields({"HD Ticket": fields})


def has_project_tickets():
    return bool(frappe.get_meta("HD Ticket").has_field(PROJECT_FIELD)
                and frappe.db.exists("HD Ticket", {PROJECT_FIELD: ["is", "set"]}))


def direct_entry(*, ticket=None, task=None):
    if not (ticket or task) or not frappe.get_meta("HD Ticket").has_field(TASK_FIELD):
        return
    filters = {"name": str(ticket)} if ticket else {TASK_FIELD: task}
    row = frappe.db.get_value("HD Ticket", filters, ["name", PROJECT_FIELD, TASK_FIELD], as_dict=True)
    if row and row.get(PROJECT_FIELD):
        return frappe._dict(ticket_id=row.name, project=row.get(PROJECT_FIELD), virtual_task=row.get(TASK_FIELD))


def can_link(ticket):
    from helpdesk.utils import is_agent
    from .lifecycle import tracked

    return bool(ticket.meta.has_field(PROJECT_FIELD)
                and "dinext_project_tasks_gantt" in frappe.get_installed_apps()
                and is_agent() and ticket.has_permission("write")
                and not ticket.get(TASK_FIELD) and not tracked(ticket.name)
                and not ("dinext_git" in frappe.get_installed_apps() and frappe.db.exists(
                    "Development Artifact Link", {"target_doctype": "HD Ticket", "target_name": str(ticket.name)}
                ))
                and frappe.has_permission("Project", "read"))


def validate_project_link(ticket, method=None):
    if not ticket.meta.has_field(PROJECT_FIELD):
        return
    previous = ticket.get_doc_before_save()
    if (ticket.get(TASK_FIELD) or None) != ((previous.get(TASK_FIELD) or None) if previous else None):
        raise frappe.PermissionError
    if ticket.has_value_changed(PROJECT_FIELD) and (
        ticket.get(PROJECT_FIELD) or (previous and previous.get(PROJECT_FIELD))
    ):
        if not can_link(ticket):
            raise frappe.PermissionError
        if ticket.get(PROJECT_FIELD) and not frappe.has_permission("Project", "read", doc=ticket.get(PROJECT_FIELD)):
            raise frappe.PermissionError


@frappe.whitelist(methods=["POST"])
def set_project(ticket: str, project: str):
    doc = frappe.get_doc("HD Ticket", ticket, for_update=True)
    if not can_link(doc):
        raise frappe.PermissionError
    if project and not frappe.has_permission("Project", "read", doc=project):
        raise frappe.PermissionError
    frappe.db.set_value("HD Ticket", doc.name, PROJECT_FIELD, project or None)
    doc.set(PROJECT_FIELD, project or None)
    ticket_changed(doc)
    return doc.get(TASK_FIELD)


def transferred_key(doctype, name):
    if not name or not frappe.db.exists("DocType", JOURNAL):
        return
    field, target = ("ticket_id", "source_id") if doctype == "HD Ticket" else ("source_id", "ticket_id")
    return frappe.db.get_value(JOURNAL, {field: name, "active": 1}, target)


def write_ticket(task):
	from dinext_project_tasks_gantt.virtual_task.helpers import TASK_TO_ISSUE_STATUS
	from .intake import native_task_entry

	entry = native_task_entry(task=task.get("name"))
	native = None if entry else direct_entry(task=task.get("name"))
	ticket_id = (entry or native).ticket_id if entry or native else transferred_key("Issue", task.get("custom_linked_issue"))
	if not ticket_id:
		return False
	from .project import update_planning

	ticket = frappe.get_doc("HD Ticket", ticket_id, for_update=True)
	ticket.check_permission("write")
	previous = task.get_doc_before_save()
	if not previous:
		frappe.throw(frappe._("Create virtual tasks from the ticket."))
	if task.has_value_changed("project") or task.has_value_changed("custom_linked_issue"):
		frappe.throw(frappe._("A transferred request cannot be moved from its project."))
	patch = {}
	for key in ("subject", "description", "status", "priority"):
		if not task.has_value_changed(key):
			continue
		value = task.get(key)
		if key == "status":
			value = TASK_TO_ISSUE_STATUS.get(value)
			if not value:
				frappe.throw(frappe._("Unknown virtual task status."))
		if key == "priority" and (
			(not native and value not in ("Low", "Medium", "High"))
			or (native and not frappe.db.exists("HD Ticket Priority", {"name": value, "disabled": 0}))
		):
			frappe.throw(frappe._("Unsupported ticket priority."))
		patch[key] = value
	planned = {field: task.get(key) for key, field in (
		("exp_end_date", "custom_expected_resolution_date"),
		("story_point", "custom_story_point"),
		("custom_include", "custom_include"),
	) if task.has_value_changed(key)}
	if task.has_value_changed("exp_start_date") and task.exp_start_date:
		opening_date = frappe.get_meta("Issue").get_field("opening_date") if not (entry or native) else None
		if entry or native or (opening_date and not opening_date.read_only):
			patch["opening_date"] = task.exp_start_date
	if task.has_value_changed("act_end_date") and task.act_end_date:
		patch["resolution_date"] = task.act_end_date
	if planned:
		update_planning(ticket, planned)
	if patch:
		ticket.flags.from_virtual_task = True
		ticket.update(patch)
		ticket.save()
	return True


def ticket_changed(doc, method=None):
	if ("dinext_project_tasks_gantt" not in frappe.get_installed_apps()
		or doc.flags.get("from_virtual_task") or (doc.flags.in_insert and method != "after_insert")):
		return
	from .intake import INTAKE, native_task_entry
	from .mapping import restore_values
	from .project import planning
	from dinext_project_tasks_gantt.virtual_task.sync.issue_to_task import sync_issue_to_virtual_task

	key = transferred_key("HD Ticket", doc.name)
	entry = direct = None
	if key:
		source = frappe.get_doc("Issue", key)
	else:
		entry = native_task_entry(ticket=doc.name, lock=True)
		if not entry:
			direct = direct_entry(ticket=doc.name)
		if not (entry or direct) or not (entry or direct).project or not doc.ticket_type:
			return
		source = frappe._dict(project=(entry or direct).project)
	if source.project and not frappe.db.exists("Project", source.project):
		return
	if direct:
		source.update({field: doc.get(native) for field, native in NATIVE_PLANNING.items()})
	else:
		source.update(planning(doc.name))
	if direct:
		category = {"Resolved": "Resolved", "Paused": "On Hold", "Open": "Open"}
		for field, value, fallback in (
			("ticket_type", doc.ticket_type, doc.ticket_type),
			("priority", doc.priority, doc.priority),
			("status", doc.status, category.get(doc.status_category, "Open")),
		):
			try:
				source.update(restore_values({field: value}))
			except KeyError:
				source["issue_type" if field == "ticket_type" else field] = fallback
	else:
		try:
			source.update(restore_values({"status": doc.status, "priority": doc.priority, "ticket_type": doc.ticket_type}))
		except KeyError:
			frappe.throw(frappe._("Virtual tasks need a shipped ticket type, priority and status."))
	source.update({field: doc.get(field) for field in ("subject", "description", "opening_date", "owner")})
	source.sla_resolution_date = doc.resolution_date
	if entry or direct:
		task = sync_native_task(source, entry or direct)
		if task and entry and task != entry.virtual_task:
			frappe.db.set_value(INTAKE, entry.name, "virtual_task", task, update_modified=False)
		elif task and direct and task != direct.virtual_task:
			doc.set(TASK_FIELD, task)
			frappe.db.set_value("HD Ticket", doc.name, TASK_FIELD, task, update_modified=False)
	else:
		sync_issue_to_virtual_task(source)
		task = frappe.db.get_value("Task", {"custom_linked_issue": key}, "name")
	if task:
		if frappe.db.has_column("Task", "story_point"):
			frappe.db.set_value("Task", task, "story_point", source.get("custom_story_point"), update_modified=False)
		copy_ticket_mirrors(doc.name)


def sync_native_task(source, entry):
	from dinext_project_tasks_gantt.virtual_task.helpers import ISSUE_TO_TASK_PRIORITY, ISSUE_TO_TASK_STATUS
	from dinext_project_tasks_gantt.virtual_task.sync.dates import apply_task_actual_dates_logic
	from dinext_project_tasks_gantt.virtual_task.sync.issue_to_task import (
		_ensure_parent_depends_on_link,
		_persist_virtual_task_or_throw,
	)

	if entry.virtual_task:
		task = frappe.get_doc("Task", entry.virtual_task, for_update=True)
	else:
		project = frappe.get_doc("Project", entry.project)
		config = next((row for row in project.get("custom_issue_setting") or []
		               if row.issue_type == source.issue_type and row.enable_virtual_task), None)
		if not config:
			return
		task = frappe.new_doc("Task")
	priority = ISSUE_TO_TASK_PRIORITY.get(source.priority, source.priority)
	values = {
		"subject": source.subject, "description": source.description, "project": entry.project,
		"status": ISSUE_TO_TASK_STATUS.get(source.status, source.status),
		"exp_start_date": source.opening_date, "exp_end_date": source.custom_expected_resolution_date,
		"custom_include": source.custom_include,
	}
	if priority in task.meta.get_field("priority").options.splitlines():
		values["priority"] = priority
	if task.meta.has_field("story_point") and "custom_story_point" in source:
		values["story_point"] = source.custom_story_point
	resolved = source.get("sla_resolution_date")
	if resolved and task.act_end_date and frappe.utils.getdate(resolved) > frappe.utils.getdate(task.act_end_date):
		values["act_end_date"] = resolved
	apply_task_actual_dates_logic(values, task.act_start_date, values.get("act_end_date", task.act_end_date),
	                              task.completed_on)
	task.update(values)
	if not entry.virtual_task:
		task.update({"type": "Issue", "owner": source.owner, "workflow_state": "_______"})
		_persist_virtual_task_or_throw(task, is_new=True)
		if config.parent_task:
			_ensure_parent_depends_on_link(task.name, config.parent_task, task.subject)
			task.parent_task = config.parent_task
			_persist_virtual_task_or_throw(task)
	else:
		_persist_virtual_task_or_throw(task)
	return task.name


def copy_ticket_mirrors(ticket):
	from .owner_access import bridge
	from .runner import JOURNAL

	from dinext_project_tasks_gantt.virtual_task.mirrors.docshare import sync_docshare_mirror
	from dinext_project_tasks_gantt.virtual_task.mirrors.tag import sync_tag_link_mirror
	from dinext_project_tasks_gantt.virtual_task.mirrors.todo import sync_todo_mirror

	pair = frappe.db.get_value(
		JOURNAL, {"ticket_id": str(ticket), "active": 1}, ["ticket_id", "assignment_state"], as_dict=True
	)
	shares = {"share_doctype": "HD Ticket", "share_name": ticket}
	if pair and (owner_share := bridge(pair)):
		shares["name"] = ["!=", owner_share]
	previous = frappe.flags.get("dinext_copy_ticket_mirrors")
	frappe.flags.dinext_copy_ticket_mirrors = str(ticket)
	try:
		for kind, filters, mirror in (
			("ToDo", {"reference_type": "HD Ticket", "reference_name": ticket, "status": "Open"}, sync_todo_mirror),
			("Tag Link", {"document_type": "HD Ticket", "document_name": ticket}, sync_tag_link_mirror),
			("DocShare", shares, sync_docshare_mirror),
		):
			for name in frappe.get_all(kind, filters=filters, pluck="name"):
				mirror(frappe.get_doc(kind, name))
	finally:
		frappe.flags.dinext_copy_ticket_mirrors = previous


def protect_task_link(doc, method=None):
	"""Skip the legacy writer before either app's before_save hooks run."""
	if "dinext_project_tasks_gantt" not in frappe.get_installed_apps():
		return
	from dinext_project_tasks_gantt.virtual_task.helpers import ITVT_DEPTH

	after_task_change(doc)
	if doc.flags.get(ITVT_DEPTH):
		return
	previous = doc.get_doc_before_save()
	target = mirror_target("Task", doc.name)
	if not target and not transferred_key("Issue", doc.get("custom_linked_issue")):
		return
	if not previous:
		frappe.throw(frappe._("Create virtual tasks from the ticket."))
	if doc.get("type") != "Issue":
		frappe.throw(frappe._("A virtual task cannot become an ordinary Task."))
	if previous.custom_linked_issue != doc.get("custom_linked_issue") or previous.project != doc.project:
		frappe.throw(frappe._("A transferred request cannot be moved from its project."))
	doc.flags[ITVT_DEPTH] = 1
	doc.flags.dinext_forwarded_to_helpdesk = True


def before_task_save(doc, method=None):
	if doc.flags.get("dinext_forwarded_to_helpdesk"):
		write_ticket(doc)


def after_task_change(doc, method=None):
	if doc.flags.pop("dinext_forwarded_to_helpdesk", False):
		from dinext_project_tasks_gantt.virtual_task.helpers import ITVT_DEPTH
		doc.flags.pop(ITVT_DEPTH, None)


def delete_native_task(ticket, method=None):
    task_name = ticket.get(TASK_FIELD)
    if not task_name:
        return
    parent_name = frappe.db.get_value("Task", task_name, "parent_task")
    if parent_name:
        parent = frappe.get_doc("Task", parent_name, for_update=True)
        remaining = [row for row in parent.depends_on if row.task != task_name]
        if len(remaining) != len(parent.depends_on):
            parent.set("depends_on", remaining)
            parent.save(ignore_permissions=True)
    frappe.delete_doc("Task", task_name, ignore_permissions=True)


def unlink_native_ticket(task, method=None):
    if entry := direct_entry(task=task.name):
        ticket = frappe.get_doc("HD Ticket", entry.ticket_id, for_update=True)
        ticket.check_permission("delete")
        if ticket.get(TASK_FIELD) != task.name:
            frappe.throw(frappe._("The ticket changed while you were editing. Review the latest values and try again."))
        frappe.db.set_value("HD Ticket", ticket.name, TASK_FIELD, None, update_modified=False)
        task.flags.dinext_ticket_to_delete = ticket.name


def delete_native_ticket(task, method=None):
    if ticket := task.flags.get("dinext_ticket_to_delete"):
        frappe.delete_doc("HD Ticket", ticket)


def lock_task_before_ticket(ticket):
    """Use the same Task-first row order as a save from the virtual task."""
    if not ticket or "dinext_project_tasks_gantt" not in frappe.get_installed_apps():
        return
    if isinstance(ticket, (dict, list)):
        ticket = frappe.db.get_value("HD Ticket", ticket, "name")
    if ticket and (target := mirror_target("HD Ticket", ticket)) and target[1]:
        frappe.db.get_value("Task", target[1], "name", for_update=True)


def mirror_target(doctype, name):
	"""Select the active counterpart for Gantt's published mirror provider."""
	from .intake import native_task_entry

	if doctype == "Issue" and transferred_key(doctype, name):
		return None, None
	if doctype == "HD Ticket":
		if entry := native_task_entry(ticket=name) or direct_entry(ticket=name):
			return "Task", entry.virtual_task
		if key := transferred_key(doctype, name):
			return "Task", frappe.db.get_value("Task", {"custom_linked_issue": key}, "name")
	if doctype == "Task":
		entry = native_task_entry(task=name) or direct_entry(task=name)
		key = None if entry else frappe.db.get_value("Task", name, "custom_linked_issue")
		ticket = entry.ticket_id if entry else transferred_key("Issue", key)
		if ticket:
			if str(ticket) == frappe.flags.get("dinext_copy_ticket_mirrors"):
				return None, None
			return "HD Ticket", ticket


def dispatch_mirror(doc, method=None):
	"""Send Helpdesk document events through the installed Gantt mirror."""
	if "dinext_project_tasks_gantt" not in frappe.get_installed_apps():
		return
	from dinext_project_tasks_gantt.virtual_task.mirrors import docshare, tag, todo

	if doc.doctype == "ToDo" and doc.reference_type == "HD Ticket":
		todo.sync_todo_mirror(doc)
	if doc.doctype == "DocShare" and doc.share_doctype == "HD Ticket":
		from .owner_access import bridge
		pair = frappe.db.get_value(JOURNAL, {"ticket_id": str(doc.share_name), "active": 1},
		                           ["ticket_id", "assignment_state"], as_dict=True)
		if pair and bridge(pair) == doc.name:
			return
		if method == "after_delete":
			docshare.delete_docshare_mirror(doc)
		else:
			docshare.sync_docshare_mirror(doc)
	if doc.doctype == "Tag Link" and doc.document_type == "HD Ticket":
		tag.sync_tag_link_mirror(doc)
