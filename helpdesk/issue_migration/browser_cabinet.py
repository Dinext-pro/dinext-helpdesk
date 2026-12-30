"""T63: an isolated Projects widget spanning Desk, Helpdesk and rollback."""
import frappe
from frappe.utils import add_days, getdate

from . import browser, runner
from .browser_split import check


def seed():
    browser.guard()
    if frappe.conf.get("dinext_issue_writer"):
        raise frappe.ValidationError("This test expects the local pilot")
    data = browser.seed()
    key, owner = data["key"], data["owner"]
    runner.rollback(key)
    data.pop("ticket")
    for row in frappe.get_doc("Workspace", "My Cabinet").roles:
        if not frappe.db.exists("Has Role", {"parent": owner, "role": row.role}):
            frappe.get_doc(doctype="Has Role", parent=owner, parenttype="User", parentfield="roles",
                           role=row.role).db_insert()
    table = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": "Task"}) else "DocPerm"
    frappe.get_doc(doctype=table, parent="Task", parenttype="DocType", parentfield="permissions",
                   role="Migration " + key, read=1, permlevel=0, if_owner=1).db_insert()
    today = getdate()
    data["dates"] = [str(add_days(today, days)) for days in (-1, 0, 2)]
    frappe.db.set_value("Issue", key, dict(status="Replied", subject=key + " request",
                        sla_resolution_by=add_days(today, 6)))
    for suffix, status, days in [("late", "Open", -1), ("today", "Working", 0),
                                 ("mirror", "Working", -4), ("closed", "Working", -5)]:
        task = frappe.get_doc(doctype="Task", name=key + "-" + suffix, subject=key + " " + suffix, project=key,
                              owner=owner, type="Issue" if suffix == "mirror" else "Task",
                              exp_end_date=add_days(today, days), status=status)
        if suffix == "mirror" and task.meta.has_field("custom_linked_issue"):
            task.custom_linked_issue = key
        task.db_insert()
        frappe.db.set_value("Task", task.name, "owner", owner)
        todo(key + "-" + suffix, "Task", task.name, owner, add_days(today, days), suffix == "closed")
    todo(key, "Issue", key, owner, add_days(today, 2))
    todo(key + "-peer", "Issue", key, data["other"], add_days(today, -6))
    frappe.clear_cache(doctype="Task")
    frappe.clear_cache(user=owner)
    return data


def todo(name, kind, ref, user, due, closed=False):
    frappe.get_doc(doctype="ToDo", name=name, status="Closed" if closed else "Open", allocated_to=user,
                   description=name, reference_type=kind, reference_name=ref, date=due).db_insert()


def seed_project_metrics():
    data = seed()
    role = "Migration " + data["key"]
    for doctype in browser.PROJECT_FORM_READ:
        if not frappe.db.exists("DocType", doctype):
            continue
        # The DocType metadata table only uses standard permissions.
        table = "DocPerm"
        if doctype != "DocType" and frappe.db.exists("Custom DocPerm", {"parent": doctype}):
            table = "Custom DocPerm"
        frappe.get_doc(doctype=table, parent=doctype, parenttype="DocType", parentfield="permissions",
                       role=role, read=1, if_owner=int(doctype == "Worker"), permlevel=0).db_insert()
    frappe.db.set_value("User", data["owner"], "dashboard", 1)
    frappe.clear_cache(user=data["owner"])
    return data


def seed_project_ticket(key, assign=False):
    from .virtual_task import set_project

    check(key)
    owner, _ = browser.users(key)
    runner.prepare()
    ticket = frappe.get_doc(
        doctype=runner.TICKET, subject=key + " Helpdesk project ticket",
        status="Open", status_category="Open", priority="Medium", ticket_type="ЗНИ",
        raised_by=owner, owner=owner,
    )
    ticket.generate_key()
    ticket.db_insert()
    if set_project(str(ticket.name), key):
        raise frappe.ValidationError("The project-only fixture must not create a virtual task")
    result = {"ticket": str(ticket.name), "subject": ticket.subject}
    if assign:
        date = getdate()
        todo(key + "-project-ticket", runner.TICKET, str(ticket.name), owner, date)
        result["due"] = str(date)
    return result


def seed_chart():
    data = seed_project_metrics()
    key = data["key"]
    # Bind the report to one synthetic customer and one temporary role.
    role = "Migration " + key
    frappe.get_doc(doctype="Customer", name=key, customer_name=key, customer_type="Company").db_insert()
    frappe.get_doc(doctype="HD Customer", name=key, customer_name=key, erpnext_customer=key).db_insert()
    frappe.db.set_value("Issue", key, "customer", key)
    frappe.get_doc(doctype="Custom DocPerm", parent="Issue", parenttype="DocType", parentfield="permissions",
                   role=role, read=0, report=1, if_owner=0, permlevel=0).db_insert()
    query = ("SELECT status AS status, COUNT(*) AS issue_count FROM `tabIssue` WHERE customer = '"
             + key + "' GROUP BY status ORDER BY FIELD(status, 'Open', 'Replied', 'On Hold', 'Resolved', 'Closed')")
    frappe.get_doc(doctype="Report", name=key, report_name=key, report_type="Query Report",
                   ref_doctype="Issue", query=query, is_standard="No", module="Support").db_insert()
    status = key + "-status"
    frappe.get_doc(doctype="Dashboard Chart", name=status, chart_name=status, chart_type="Report",
                   type="Bar", timeseries=0, report_name=key, x_field="status",
                   filters_json='{"translate_data":1}', dynamic_filters_json="{}").db_insert()
    frappe.get_doc(doctype="Dashboard Chart Field", parent=status, parenttype="Dashboard Chart",
                   parentfield="y_axis", y_field="issue_count").db_insert()
    for kind, name in (("Report", key), ("Dashboard Chart", status), ("Dashboard Chart", key)):
        frappe.get_doc(doctype="Has Role", parent=name, parenttype=kind, parentfield="roles", role=role).db_insert()
    frappe.get_doc(doctype="Dashboard Chart", name=key, chart_name=key, chart_type="Group By",
                   document_type="Issue", group_by_type="Count", group_by_based_on="priority",
                   number_of_groups=5, type="Donut", timeseries=0, is_public=0,
                   filters_json='[["Issue","status","=","Replied"]]', dynamic_filters_json="[]").db_insert()
    return data


def transfer(key):
    check(key)
    owner, _ = browser.users(key)
    if frappe.db.exists("DocPerm", {"parent": "DocType", "role": "Migration " + key, "read": 1}):
        # The project fixture's permission is committed by a separate Bench command.
        # Warm the shared metadata from that committed state before opening Desk.
        for doctype in browser.PROJECT_FORM_READ:
            frappe.clear_cache(doctype=doctype)
        for doctype in browser.PROJECT_FORM_READ:
            if doctype == "Worker":
                continue
            if frappe.db.exists("DocType", doctype) and not frappe.has_permission(doctype, "read", user=owner):
                frappe.throw(f"The project browser test user cannot read {doctype}")
    name = runner.apply(key)
    runner.move_links(key)
    runner.activate(key)
    assert frappe.db.get_value("ToDo", key, "reference_type") == "HD Ticket"
    frappe.db.set_value("HD Ticket", name, "subject", key + " updated")
    if frappe.db.exists("Report", {"name": key, "ref_doctype": "Issue"}):
        # The report role was committed by the seed command. Rebuild metadata
        # before a browser worker evaluates permissions for the new role.
        browser.invalidate_permissions()
        assert frappe.has_permission("Issue", "report", user=owner)
    return dict(ticket=name, url=runner.destination(key))


def reverse(key):
    check(key)
    if frappe.db.exists(runner.JOURNAL, key):
        runner.reverse_delta(key)
        runner.rollback(key)
    assert frappe.db.get_value("ToDo", key, "reference_type") == "Issue"
    return frappe.db.get_value("Issue", key, "subject")


def cleanup(key):
    check(key)
    reverse(key)
    frappe.db.delete("Dashboard Chart", {"name": key, "chart_name": key, "document_type": "Issue",
                                        "group_by_based_on": "priority", "owner": "Administrator"})
    status = key + "-status"
    if frappe.db.exists("Report", {"name": key, "ref_doctype": "Issue", "owner": "Administrator"}):
        frappe.db.delete("Dashboard Chart Field", {"parent": status, "parenttype": "Dashboard Chart"})
        frappe.db.delete("Dashboard Chart", {"name": status, "report_name": key})
        frappe.db.delete("Has Role", {"parent": ["in", [key, status]], "parenttype": ["in", ["Report", "Dashboard Chart"]],
                                      "role": "Migration " + key})
        frappe.db.delete("Report", {"name": key, "report_type": "Query Report"})
        frappe.db.set_value("Issue", key, "customer", None, update_modified=False)
        frappe.db.delete("HD Customer", {"name": key, "erpnext_customer": key})
        frappe.db.delete("Customer", {"name": key, "customer_name": key})
    owner, peer = browser.users(key)
    project_ticket = {
        "subject": key + " Helpdesk project ticket", "owner": owner, "raised_by": owner,
        "dinext_project": key, "dinext_virtual_task": ["is", "not set"],
    }
    if ticket := frappe.db.get_value(runner.TICKET, project_ticket):
        frappe.db.delete("ToDo", {"name": key + "-project-ticket", "allocated_to": owner,
                                  "reference_type": runner.TICKET, "reference_name": ticket})
        frappe.db.delete(runner.TICKET, {"name": ticket, **project_ticket})
    tasks = [key + "-" + suffix for suffix in ("late", "today", "mirror", "closed")]
    frappe.db.delete("ToDo", {"name": ["in", [key, key + "-peer"]], "reference_type": "Issue",
                               "reference_name": key, "allocated_to": ["in", [owner, peer]]})
    frappe.db.delete("ToDo", {"name": ["in", tasks], "reference_type": "Task",
                               "reference_name": ["in", tasks], "allocated_to": owner})
    frappe.db.delete("Task", {"name": ["in", tasks], "project": key, "owner": owner})
    frappe.db.delete("Dinext Dashboard Layout", {"scope_user": owner})
    return browser.cleanup(key)
