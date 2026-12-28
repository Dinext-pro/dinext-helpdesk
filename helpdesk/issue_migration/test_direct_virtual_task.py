"""A new Helpdesk ticket participates in the configured virtual Task workflow."""

import frappe
from frappe.utils import add_days, getdate

from . import browser, project as planning, runner, virtual_task


def run():
    browser.guard()
    was_in_test = frappe.flags.in_test
    try:
        runner.prepare()
        key = browser.test_site.seed()
        project = frappe.get_doc("Project", key)
        project.append("custom_issue_setting", {"issue_type": "Инцидент", "enable_virtual_task": 1}).db_insert()

        ticket = frappe.get_doc(doctype="HD Ticket", subject=key, status="Open", status_category="Open",
                               priority="Medium", ticket_type="Incident", raised_by="fixture@example.invalid",
                               dinext_project=key)
        ticket.generate_key()
        ticket.db_insert()
        virtual_task.ticket_changed(ticket, "after_insert")
        task_name = frappe.db.get_value("HD Ticket", ticket.name, virtual_task.TASK_FIELD)
        assert task_name
        assert not frappe.db.exists("Dinext Issue Transfer", {"ticket_id": str(ticket.name)})
        assert not frappe.db.exists("Dinext Helpdesk Intake", {"ticket_id": str(ticket.name)})
        assert not frappe.db.get_value("Task", task_name, "custom_linked_issue")

        ticket.reload()
        ticket.subject = f"{key} ticket update"
        ticket.save()
        assert frappe.db.get_value("Task", task_name, "subject") == ticket.subject
        assert frappe.db.get_value("HD Ticket", ticket.name, virtual_task.TASK_FIELD) == task_name
        expected = add_days(getdate(), 2)
        planning.update_planning(ticket, {"custom_expected_resolution_date": expected, "custom_include": 1})
        planning.sync_virtual_planning(ticket, None)
        assert frappe.db.get_value("Task", task_name, ["exp_end_date", "custom_include"]) == (getdate(expected), 1)

        task = frappe.get_doc("Task", task_name)
        task.subject = f"{key} task update"
        task.priority = "High"
        due = add_days(getdate(), 4)
        task.exp_end_date = due
        task.save()

        ticket.reload()
        assert (ticket.subject, ticket.priority, getdate(ticket.dinext_expected_resolution_date)) == (
            task.subject, "High", getdate(due),
        )
        assert frappe.db.get_value("Issue", key, "subject") == key
        assert virtual_task.mirror_target("Task", task_name) == ("HD Ticket", str(ticket.name))
        assert virtual_task.mirror_target("HD Ticket", ticket.name) == ("Task", task_name)
        frappe.flags.in_test = True
        frappe.db.savepoint("native_delete")
        frappe.delete_doc("Task", task_name)
        assert not frappe.db.exists("HD Ticket", ticket.name)
        frappe.db.rollback(save_point="native_delete")
        frappe.delete_doc("HD Ticket", ticket.name)
        assert not frappe.db.exists("Task", task_name)
        assert frappe.db.exists("Issue", key)
    finally:
        frappe.flags.in_test = was_in_test
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
