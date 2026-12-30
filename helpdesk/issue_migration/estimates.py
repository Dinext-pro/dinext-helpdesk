"""Edits are journaled until reverse_delta. Only approval posts planned hours."""
import math

import frappe

from .runner import JOURNAL, digest, encode
from .access import source_access

APPROVED = "Согласовано"
SCRIPT = "Issue_Estimations_Project_Work_Effort_Check"


def overlay(issue, state):
    edits = state.get("estimate_edits", {})
    if not edits:
        return
    original = {row.name: row for row in issue.get("estimations") or []}
    for name in state.get("estimate_order", list(edits)):
        values = edits[name]
        row = original.get(name)
        if values is None:
            if row:
                issue.remove(row)
        elif row:
            row.update(values)
        else:
            issue.append("estimations", dict(values, name=name, __islocal=1))
    for index, row in enumerate(issue.get("estimations") or [], 1):
        row.idx = index


def options(field):
    return frappe.get_meta("Issue Estimations").get_field(field).options.splitlines()


def permitted(issue, action):
    table = issue.meta.get_field("estimations")
    if not table:
        return False
    child = frappe.get_meta(table.options)
    fields = [table] + [child.get_field(f) for f in ("project_role", "grade", "status", "task", "category1")]
    return all(f and not (action == "write" and f.read_only)
               and (not f.permlevel or f.permlevel in issue.get_permlevel_access(action)) for f in fields)


def describe(data, issue, ticket, state):
    if not permitted(issue, "read"):
        return
    rows = issue.get("estimations") or []
    data["estimations"] = [
        dict(name=r.name, role=r.project_role, grade=r.grade, status=r.status, task=r.task,
             category=r.category1 or r.category, locked=r.status == APPROVED,
             removable=r.status != APPROVED and not r.grade)
        for r in rows if not r.task or (frappe.db.exists("Task", r.task)
                                       and frappe.has_permission("Task", "read", doc=r.task))
    ]
    data["can_edit_estimates"] = bool(
        ticket.has_permission("write") and source_access(issue.name, ticket.name, frappe.session.user, "write")
        and permitted(issue, "write")
        and len(rows) == len(data["estimations"])
    )
    if data["can_edit_estimates"]:
        data.update(estimate_version=digest([issue.name, data["estimations"], state.get("estimate_edits"),
                                             ticket.opening_date, data.get("expected"), data["roles"]]),
                    estimate_categories=options("category1"), estimate_statuses=options("status"))


def post_hours(issue, ticket, row):
    task = row.task
    if not task:
        matches = frappe.get_all("Task", filters={"custom_linked_issue": issue.name, "project": issue.project},
                                 pluck="name", limit=2)
        if len(matches) != 1:
            frappe.throw(frappe._("Select a unique project task before approval"))
        task = matches[0]
    task_doc = frappe.get_doc("Task", task, for_update=True)
    task_doc.check_permission("read")
    if task_doc.project != issue.project or issue.name not in (task_doc.issue, task_doc.get("custom_linked_issue")):
        raise frappe.PermissionError
    if not ticket.opening_date or (issue.custom_expected_resolution_date and
            frappe.utils.getdate(issue.custom_expected_resolution_date) < frappe.utils.getdate(ticket.opening_date)):
        frappe.throw(frappe._("Check the planning dates before approval"))
    kind = "Project Work Efforts"
    filters = {"pwe_project": issue.project, "pwe_task": task, "pwe_project_role": row.project_role}
    if frappe.db.get_value(kind, filters, "name", for_update=True):
        frappe.throw(frappe._("This task and role already have a plan. Reconcile it before approval."))
    script = frappe.get_doc("Server Script", SCRIPT)
    if script.disabled or script.reference_doctype != "Issue" or script.doctype_event != "After Save":
        frappe.throw(frappe._("The Issue work effort rule is unavailable"))
    # Run the installed rule just for the newly approved row, never prior approvals.
    source = frappe.get_doc("Issue", issue.name)
    source.opening_date = ticket.opening_date
    source.custom_expected_resolution_date = issue.custom_expected_resolution_date
    source.set("estimations", [])
    source.append("estimations", dict(row.as_dict(), task=task))
    script.execute_doc(source)
    name = frappe.db.get_value(kind, filters, "name")
    if not name or not frappe.get_doc(kind, name).pwe_amount:
        frappe.throw(frappe._("No working hours were allocated"))


@frappe.whitelist(methods=["POST"])
def change(ticket: str, version: str, values: str):
    from helpdesk.utils import is_agent
    from .project import context, planning

    if not is_agent():
        raise frappe.PermissionError
    doc = frappe.get_doc("HD Ticket", ticket, for_update=True)
    doc.check_permission("read")
    doc.check_permission("write")
    pair = frappe.db.get_value(JOURNAL, {"ticket_id": str(doc.name), "active": 1},
                               ["name", "source_id", "assignment_state"], as_dict=True, for_update=True)
    if not pair:
        raise frappe.PermissionError
    issue = frappe.get_doc("Issue", pair.source_id)
    if not source_access(issue.name, doc.name, frappe.session.user, "write"):
        raise frappe.PermissionError
    state = frappe.parse_json(pair.assignment_state)
    current = context(doc)
    if not current or not current.get("can_edit_estimates"):
        raise frappe.PermissionError
    if version != current["estimate_version"]:
        frappe.throw(frappe._("Reload the ticket before changing estimates"))
    item = frappe.parse_json(values)
    if not isinstance(item, dict) or set(item) - {"name", "role", "grade", "category", "status", "task", "remove"}:
        frappe.throw(frappe._("Invalid estimate fields"))
    if ("remove" in item and item["remove"] is not True) or isinstance(item.get("grade"), bool):
        frappe.throw(frappe._("Invalid estimate values"))
    issue.update(planning(doc.name))
    overlay(issue, state)
    name = item.get("name")
    row = next((r for r in issue.estimations if r.name == name), None)
    if name and not row:
        raise frappe.PermissionError
    if row and row.status == APPROVED:
        frappe.throw(frappe._("Approved estimates are locked"))
    edits = state.setdefault("estimate_edits", {})
    if item.get("remove"):
        if not row or row.grade or set(item) != {"name", "remove"}:
            frappe.throw(frappe._("Cannot remove a graded estimate"))
        edits[name] = None
    else:
        if item.get("role") not in current["roles"]:
            frappe.throw(frappe._("Select a role from the project team"))
        try:
            grade = float(item.get("grade"))
        except (ValueError, TypeError, OverflowError):
            frappe.throw(frappe._("Invalid grade"))
        if not math.isfinite(grade) or grade < 0 or (row and row.grade and not grade):
            frappe.throw(frappe._("Invalid grade"))
        statuses = current["estimate_statuses"]
        status = item.get("status") or (row and row.status) or statuses[0]
        category = item.get("category") or (row and row.category1) or current["estimate_categories"][0]
        if status not in statuses or category not in current["estimate_categories"]:
            frappe.throw(frappe._("Unknown estimate status or category"))
        task = item.get("task", row.task if row else None) or None
        if task:
            if not isinstance(task, str) or not frappe.db.exists("Task", task):
                raise frappe.PermissionError
            linked = frappe.get_doc("Task", task)
            linked.check_permission("read")
            if linked.project != issue.project or issue.name not in (linked.issue, linked.get("custom_linked_issue")):
                raise frappe.PermissionError
        name = name or frappe.generate_hash(length=16)
        fields = dict(grade=grade, project_role=item["role"], category1=category, status=status, task=task)
        fields.update(modified=frappe.utils.now(), modified_by=frappe.session.user)
        if not row:
            fields.update(creation=fields["modified"], owner=frappe.session.user)
        elif row.is_new():
            fields.update(creation=row.creation, owner=row.owner)
        if status == APPROVED:
            if grade <= 0 or category != current["estimate_categories"][0]:
                frappe.throw(frappe._("Approval requires positive hours"))
            post_hours(issue, doc, frappe.get_doc(doctype="Issue Estimations", name=name, **fields))
        edits[name] = fields
    order = state.setdefault("estimate_order", [])
    if name not in order:
        order.append(name)
    frappe.db.set_value(JOURNAL, pair.name, "assignment_state", encode(state), update_modified=False)
    return context(doc)
