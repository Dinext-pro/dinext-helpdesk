"""Resolve timesheet work items without changing the legacy position key."""
import frappe


def exclude_transferred_mirrors(tasks):
    """Do not let the Gantt mirror offer a second line or bypass custom_include."""
    journal = "Dinext Issue Transfer"
    if not tasks or not frappe.db.exists("DocType", journal) or not frappe.get_meta("Task").has_field("custom_linked_issue"):
        return
    mirrors = frappe.get_all("Task", filters={"name": ["in", list(tasks)], "type": "Issue",
                             "custom_linked_issue": ["is", "set"]}, fields=["name", "custom_linked_issue"])
    if mirrors:
        active = set(frappe.get_all(journal, filters={"active": 1,
                         "source_id": ["in", [row.custom_linked_issue for row in mirrors]]}, pluck="source_id"))
        tasks.difference_update(row.name for row in mirrors if row.custom_linked_issue in active)


def eligible_ticket(ticket_id, owner, fallback):
    from .project import planning

    ticket = frappe.get_doc("HD Ticket", ticket_id)
    if not all(frappe.has_permission("HD Ticket", "read", doc=ticket, user=user)
               for user in {owner, frappe.session.user}):
        return
    if frappe.utils.cint(planning(ticket.name).get("custom_include", fallback)):
        return ticket


def assignment_source(doctype, name, owner, included):
    """Validate positions against the same active assignment as the picker."""
    if doctype == "Task":
        if not frappe.utils.cint(included):
            return doctype, name, 0
        from .virtual_task import direct_entry
        if entry := direct_entry(task=name):
            return doctype, name, int(bool(eligible_ticket(entry.ticket_id, owner, included)))
        candidates = {name}
        exclude_transferred_mirrors(candidates)
        return doctype, name, included if candidates else 0
    journal = "Dinext Issue Transfer"
    if doctype == "Issue" and frappe.db.exists("DocType", journal):
        ticket_id = frappe.db.get_value(journal, {"active": 1, "source_id": name}, "ticket_id")
        if ticket_id:
            return "HD Ticket", ticket_id, int(bool(eligible_ticket(ticket_id, owner, included)))
    return doctype, name, included


def transferred_issues(owner, projects, issues, tickets):
    """Resolve assigned tickets while retaining Issue IDs in historical positions."""
    journal = "Dinext Issue Transfer"
    if not frappe.db.exists("DocType", journal):
        return []
    if issues:
        frozen = frappe.get_all(journal, filters={"active": 1, "source_id": ["in", list(issues)]},
                                pluck="source_id")
        issues.difference_update(frozen)
    if not tickets:
        return []
    pairs = frappe.get_all(journal, filters={"active": 1, "ticket_id": ["in", list(tickets)]},
                           fields=["source_id", "ticket_id"])
    if not pairs:
        return []
    candidates = frappe.get_all(
        "Issue",
        fields=["name", "project", "custom_include"],
        filters={"name": ["in", [pair.source_id for pair in pairs]], "project": ["in", projects]},
    )
    by_key = {row.name: row for row in candidates}
    results = []
    for pair in pairs:
        row = by_key.get(pair.source_id)
        if not row:
            continue
        ticket = eligible_ticket(pair.ticket_id, owner, row.custom_include)
        if ticket:
            ticket.apply_fieldlevel_read_permissions()
            row.update({"subject": ticket.subject, "custom_include": 1})
            results.append(row)
    return results
def provider(operation, **arguments):
    if operation == "source":
        return assignment_source(**arguments)
    if operation != "selection":
        return

    from .runner import JOURNAL
    if not frappe.db.exists("DocType", JOURNAL):
        return

    owner = arguments["owner"]
    tasks, issues = set(arguments["tasks"]), set(arguments["issues"])
    doctypes = arguments["doctypes"]
    if "Task" in doctypes:
        exclude_transferred_mirrors(tasks)
        from .virtual_task import TASK_FIELD
        if frappe.get_meta("HD Ticket").has_field(TASK_FIELD) and tasks:
            for ticket in frappe.get_all("HD Ticket", filters={TASK_FIELD: ["in", sorted(tasks)]},
                                         fields=["name", TASK_FIELD]):
                if not eligible_ticket(ticket.name, owner, 1):
                    tasks.discard(ticket.get(TASK_FIELD))
    rows = []
    if "Issue" in doctypes and arguments["projects"]:
        tickets = set(frappe.get_all(
            "ToDo", filters={"allocated_to": owner, "status": "Open", "reference_type": "HD Ticket"},
            pluck="reference_name",
        ))
        tickets.update(frappe.get_all(
            "DocShare", filters={"user": owner, "read": 1, "share_doctype": "HD Ticket"},
            pluck="share_name",
        ))
        rows = transferred_issues(owner, arguments["projects"], issues, tickets)
        # Some released schemas only have sla_resolution_date.
        if issues and not frappe.get_meta("Issue").has_field("resolution_date"):
            rows.extend(frappe.get_all(
                "Issue", fields=["name", "subject", "project", "custom_include"],
                filters={"project": ["in", arguments["projects"]], "name": ["in", list(issues)],
                         "custom_include": 1}, limit=10000,
            ))
            issues.clear()
    return {"tasks": tasks, "issues": issues, "issue_rows": rows}
