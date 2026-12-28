"""Timesheet picker and copy preserve the stable Issue key and prior period."""
import frappe

from . import browser, runner
from .project import update_planning


def setup():
    data = browser.seed()
    key, worker = data["key"], data["owner"]
    runner.rollback(key)
    frappe.db.set_value("Issue", key, "custom_include", 1)
    template = frappe.get_doc(doctype="Timesheet Template", name=key, ttsubject=key, enabled=1,
                              ttreporting_period="Месячный", maximum_hours=24)
    template.db_insert()
    template.append("doctype_for_timesheet", {"dtdoctype": "Issue"}).db_insert()
    template.append("doctype_for_timesheet", {"dtdoctype": "Task"}).db_insert()
    frappe.get_doc(doctype="Worker", name=key, wuser=worker, wtimesheet_template=key).db_insert()
    for suffix, start, end in (("-prev", "2099-01-01", "2099-01-31"), ("-now", "2099-02-01", "2099-02-28")):
        frappe.get_doc(doctype="User Timesheet", name=key + suffix, timesheet_from=worker,
                       ut_status="Draft", timesheet_from_name=key, ts_valid_from=start, ts_valid_for=end, ts_from_template=key).db_insert()
    role = frappe.db.get_value("Project Role", {}, "name")
    assert role
    frappe.db.set_value("Project Team Details", {"parent": key, "pt_participant": worker}, "pt_role", role)
    position = dict(document_type="Issue", document_name=key, project=key, user=worker, project_role=role)
    frappe.db.set_value("User Timesheet", key + "-prev", "ts_date_of_dispatch", frappe.utils.add_days(frappe.utils.today(), -1))
    prior = frappe.get_doc(doctype="User Timesheet Position", name=key + "-old",
                           user_timesheet=key + "-prev", **position)
    prior.db_insert()
    todo = frappe.get_doc(doctype="ToDo", name=key, reference_type="Issue", reference_name=key,
                          allocated_to=worker, status="Open", description=key)
    todo.db_insert()
    todo.update_in_reference()
    frappe.get_doc(doctype="Has Role", parent=worker, parenttype="User",
                   parentfield="roles", role="Dinext_Worker").db_insert()
    frappe.clear_cache(user=worker)
    return data, prior, position, todo


def run():
    browser.guard()
    from dinext_timesheets.dinext_timesheets.user_timesheet.tasks import load_projects_remap2_customers
    from dinext_timesheets.dinext_timesheets.user_timesheet.copy_positions import copy_from_previous_timesheet
    from dinext_timesheets.dinext_timesheets.user_timesheet.api import get_timesheet_tasks
    from helpdesk.api.ticket import timesheet_reminder
    from dinext_timesheets.workflow_approval import _validate_position_links

    try:
        data, prior, position, todo = setup()
        key, worker = data["key"], data["owner"]
        frappe.db.set_value("User Timesheet", key + "-prev", {
            "ut_status": "Approved", "total_hours_worked": 7.5, "total_hours_utilized": 6.25,
        })
        frappe.db.set_value("User Timesheet", key + "-now", "ts_date_of_dispatch",
                            frappe.utils.add_days(frappe.utils.today(), -1))
        frappe.db.set_value(prior.doctype, prior.name, "all_hours", 7.5)
        prior.append("table", {"date": "2099-01-11", "hours": 7.5, "utilized_hours": 6.25}).db_insert()
        original = frappe.get_doc(prior.doctype, prior.name).as_dict()
        approved = frappe.get_doc("User Timesheet", key + "-prev").as_dict()
        assert original["table"][0]["hours"] == 7.5 and approved["total_hours_utilized"] == 6.25

        def pick():
            tree = load_projects_remap2_customers(key, "2099-02-01", "2099-02-28", worker)
            return [item for customer in tree for projects in customer.values() for project in projects
                    for item in project["tasks_issues"] if item["name"] == key]

        def copy():
            return copy_from_previous_timesheet({"name": key + "-now"})["data"]

        def validate():
            return _validate_position_links(frappe.get_doc("User Timesheet", key + "-now"),
                                            frappe._dict(position), frappe.get_doc("Timesheet Template", key))

        assert len(pick()) == 1
        assert not validate(), validate()
        name = runner.apply(key)
        runner.move_links(key)
        runner.activate(key)
        new = key + " updated"
        frappe.db.set_value("HD Ticket", name, "subject", new)
        ticket = frappe.get_doc("HD Ticket", name)
        native = frappe.new_doc("HD Ticket")
        native.subject = key
        native.generate_key()
        native.db_insert()
        native.owner = worker
        frappe.db.set_value("HD Ticket", native.name, {"owner": worker, "raised_by": worker})
        assert not validate(), validate()
        assert [item["subject"] for item in pick()] == [new]
        frappe.set_user(worker)
        try:
            assert not validate(), validate()
            summary = timesheet_reminder(str(name))
            assert summary["value"] == 1 and summary["route_options"]["timesheet_from"] == worker
            assert not timesheet_reminder(str(native.name))
            tree = get_timesheet_tasks(key, "2099-02-01", "2099-02-28", worker)
            assert [item["subject"] for customer in tree for projects in customer.values() for project in projects
                    for item in project["tasks_issues"] if item["name"] == key] == [new]
        finally:
            frappe.set_user("Administrator")
        if frappe.get_meta("Task").has_field("custom_linked_issue"):
            mirror = key + "-mirror"
            frappe.get_doc(doctype="Task", name=mirror, type="Issue", project=key, subject=key,
                           status="Open", custom_linked_issue=key, custom_include=1, is_milestone=0,
                           exp_start_date="2099-01-01", exp_end_date="2099-02-20").db_insert()
            frappe.get_doc(doctype="ToDo", reference_type="Task", reference_name=mirror,
                           allocated_to=worker, status="Open", description=key).db_insert()
            tree = load_projects_remap2_customers(key, "2099-02-01", "2099-02-28", worker)
            assert not any(item["name"] == mirror for customer in tree for projects in customer.values()
                           for project in projects for item in project["tasks_issues"])
        copied = copy()
        assert copied["copied_count"] == 1 and copied["positions"][0]["document_name"] == key
        assert copied["positions"][0]["document_type"] == "Issue"
        frappe.db.set_value("ToDo", todo.name, "status", "Closed", update_modified=False)
        assert not pick() and validate()
        frappe.db.set_value("ToDo", todo.name, "status", "Open", update_modified=False)
        assert len(pick()) == 1
        update_planning(ticket, {"custom_include": 0})
        assert not pick() and copy()["invalid_count"] == 1 and validate()
        update_planning(ticket, {"custom_include": 1})
        frappe.get_doc(doctype=prior.doctype, name=key + "-dup",
                       user_timesheet=key + "-now", **position).db_insert()
        assert copy()["duplicates_count"] == 1
        assert frappe.get_doc("User Timesheet", key + "-prev").as_dict() == approved
        assert frappe.get_doc(prior.doctype, prior.name).as_dict() == original
        runner.reverse_delta(key)
        runner.rollback(key)
        assert [item["subject"] for item in pick()] == [new]
        assert frappe.get_doc(prior.doctype, prior.name).as_dict() == original
        assert frappe.get_doc("User Timesheet", key + "-prev").as_dict() == approved
    finally:
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
