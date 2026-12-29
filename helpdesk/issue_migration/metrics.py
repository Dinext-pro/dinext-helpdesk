"""Project metrics under the existing get_project_metrics API contract."""
from collections import Counter

import frappe

from . import cards
from .runner import TICKET
from .virtual_task import PROJECT_FIELD


def extend_bootinfo(bootinfo):
    bootinfo["dinext_helpdesk_project_metrics"] = cards.enabled() or bool(
        frappe.get_meta(TICKET).has_field(PROJECT_FIELD)
        and frappe.db.exists(TICKET, {PROJECT_FIELD: ["is", "set"]})
    )


def project_scope(project):
    if not project:
        raise frappe.ValidationError("Parameter 'project' is required")
    frappe.get_doc("Project", project).check_permission("read")
    return [("project", "=", project)]


def series(counts):
    return {"labels": [key or frappe._("Не задано") for key in counts],
            "counts": list(counts.values())}


def raw(counts):
    return [{"k": key, "c": count} for key, count in counts.items()]


@frappe.whitelist()
def project_metrics(project: str):
    scope = project_scope(project)
    tasks = list(cards.readable("Task", {"name", "status", "priority", "_assign"},
                                {"project": project, "docstatus": ["!=", 2]}))
    status = Counter(task.status or "" for task in tasks)
    priority = Counter(task.priority or "" for task in tasks)
    assignees = Counter()
    unassigned = "__UNASSIGNED__"
    for task in tasks:
        users = frappe.parse_json(task.get("_assign") or "[]")
        assignees.update(users or [unassigned])
    names = [user for user in assignees if user != unassigned]
    full_names = {}
    if names and frappe.has_permission("User", "read"):
        full_names = dict(frappe.get_list("User", filters={"name": ["in", names]},
                                         fields=["name", "full_name"], as_list=True, limit_page_length=0))
    assignments = assignees.most_common()
    issues = cards.issue_rows(scope, extra={"issue_type"})
    issue_counts = Counter(row.issue_type or "" for row in issues)
    return {
        "total_tasks": len(tasks),
        "tasks_by_status": series(status),
        "tasks_by_priority": series(priority),
        "tasks_by_assignee": {
            "keys": ["" if user == unassigned else user for user, _ in assignments],
            "labels": [frappe._("Не задано") if user == unassigned else full_names.get(user) or user
                       for user, _ in assignments],
            "counts": [count for _, count in assignments],
        },
        "issues_by_type": series(issue_counts),
        "raw": {"status": raw(status), "priority": raw(priority), "assignee": assignments,
                "issue": raw(issue_counts)},
    }


@frappe.whitelist()
def project_issues(project: str, open_only: bool = False, details: bool = False):
    scope = project_scope(project)
    if open_only:
        scope.append(("status", "=", "Open"))
    rows = cards.issue_rows(scope)
    response = {"count": len(rows), "open_count": sum(row.status == "Open" for row in rows)}
    if details:
        cards.add_details(response, rows)
    return response
