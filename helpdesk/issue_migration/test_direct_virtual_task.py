"""A new Helpdesk ticket participates in the configured virtual Task workflow."""

import frappe
from frappe import share
from frappe.utils import add_days, getdate

from . import browser, project as planning, runner, virtual_task


def expect_status_rejected(doc, message):
    frappe.db.savepoint("blocked_virtual_status")
    try:
        doc.save()
    except frappe.ValidationError as error:
        assert frappe._(message) in str(error)
    else:
        raise AssertionError(message)
    finally:
        frappe.db.rollback(save_point="blocked_virtual_status")
        doc.reload()


def check_status_sync(ticket, task_name, key):
    frappe.db.savepoint("virtual_status_sync")
    try:
        ticket.status = "Closed"
        expect_status_rejected(ticket, "A resolution is required.")
        assert ticket.status == "Open"
        assert frappe.db.get_value("Task", task_name, "status") == "Open"

        resolution = planning.context(ticket)["resolution"]
        assert resolution["editable"] and not resolution["value"]
        saved = planning.set_resolution(str(ticket.name), "Verified the fix", resolution["revision"])
        assert saved["resolution"]["value"] == "Verified the fix"
        ticket.reload()
        child = frappe.get_doc(doctype="Task", name=key + "-review", project=key, subject=key,
                               status="Pending Review", parent_task=task_name)
        child.db_insert()
        descendant = frappe.get_doc(doctype="Task", name=key + "-review-child", project=key, subject=key,
                                    status="Open", parent_task=child.name)
        descendant.db_insert()
        linked_tasks = "Complete the linked tasks before closing this ticket."
        ticket.status = "Resolved"
        expect_status_rejected(ticket, linked_tasks)
        assert ticket.status == "Open"
        assert frappe.db.get_value("Task", task_name, "status") == "Open"

        frappe.db.set_value("Task", descendant.name, "status", "Completed")
        ticket.status = "Resolved"
        ticket.save()
        task = frappe.get_doc("Task", task_name)
        assert task.status == "Pending Review"
        task.status = "Completed"
        expect_status_rejected(task, linked_tasks)
        assert task.status == "Pending Review"
        assert ticket.reload().status == "Resolved"

        frappe.db.set_value("Task", child.name, "status", "Completed")
        frappe.db.set_value("Project", key, "is_active", "No")
        ticket.status = "Closed"
        expect_status_rejected(ticket, "The project is inactive.")
        assert frappe.db.get_value("Task", task_name, "status") == "Pending Review"
        assert ticket.status == "Resolved"

        frappe.db.set_value("Project", key, "is_active", "Yes")
        task.status = "Completed"
        task.save()
        assert ticket.reload().status == "Closed"
        assert task.reload().status == "Completed"
        assert ticket.dinext_virtual_task == task.name
    finally:
        frappe.db.rollback(save_point="virtual_status_sync")
        ticket.reload()


def check_project_status_without_task(key):
    ticket = frappe.get_doc(doctype="HD Ticket", subject=key + " project only",
                            status="Open", status_category="Open", priority="Medium",
                            ticket_type="ЗНИ", raised_by="fixture@example.invalid")
    ticket.generate_key()
    ticket.db_insert()
    assert not virtual_task.set_project(str(ticket.name), key)
    ticket.reload()
    assert ticket.dinext_project == key and not ticket.dinext_virtual_task
    for status in ("Resolved", "Closed"):
        ticket.status = status
        expect_status_rejected(ticket, "A resolution is required.")
        assert ticket.status == "Open"

    resolution = planning.context(ticket)["resolution"]
    assert resolution["editable"]
    planning.set_resolution(str(ticket.name), "Reviewed the project request", resolution["revision"])
    ticket.reload()
    frappe.db.set_value("Project", key, "is_active", "No")
    for status in ("Resolved", "Closed"):
        ticket.status = status
        expect_status_rejected(ticket, "The project is inactive.")
        assert ticket.status == "Open"

    unrelated = frappe.get_doc(doctype="Task", name=key + "-unrelated", project=key,
                               subject=key + " unrelated", status="Open")
    unrelated.db_insert()
    frappe.db.set_value("Project", key, "is_active", "Yes")
    ticket.status = "Resolved"
    ticket.save()
    ticket.status = "Closed"
    ticket.save()
    assert ticket.reload().status == "Closed"
    assert not ticket.dinext_virtual_task
    assert unrelated.reload().status == "Open"


def check_pending_project_link(key):
    savepoint = "pending_ticket_project"
    frappe.db.savepoint(savepoint)
    try:
        name = runner.apply(key)
        assert not frappe.db.get_value(runner.JOURNAL, key, "active")
        ticket = frappe.get_doc("HD Ticket", name)
        assert not (planning.context(ticket) or {}).get("can_link_project")
        try:
            virtual_task.set_project(name, key)
        except frappe.PermissionError:
            pass
        else:
            raise AssertionError("A pending ticket accepted a direct project link")
        assert not ticket.reload().get(virtual_task.PROJECT_FIELD)
        assert not ticket.get(virtual_task.TASK_FIELD)
        assert runner.reconcile(key)["ok"]
    finally:
        frappe.db.rollback(save_point=savepoint)


def run():
    browser.guard()
    was_in_test = frappe.flags.in_test
    was_muted = frappe.flags.mute_emails
    frappe.flags.mute_emails = True
    try:
        runner.prepare()
        key = browser.test_site.seed()
        project = frappe.get_doc("Project", key)
        project.append("custom_issue_setting", {"issue_type": "Инцидент", "enable_virtual_task": 1}).db_insert()

        check_pending_project_link(key)
        check_project_status_without_task(key)

        ticket = frappe.get_doc(doctype="HD Ticket", subject=key, status="Open", status_category="Open",
                               priority="Medium", ticket_type="Incident", raised_by="fixture@example.invalid")
        ticket.generate_key()
        ticket.db_insert()
        tag = key + "-before-link"
        ticket.add_tag(tag)
        share.add("HD Ticket", ticket.name, "Administrator", write=1, notify=0)
        existing_todo = frappe.get_doc(doctype="ToDo", reference_type="HD Ticket", reference_name=ticket.name,
                                     allocated_to="Administrator", description=key, status="Open").insert()
        task_name = virtual_task.set_project(str(ticket.name), key)
        assert task_name
        assert not frappe.db.exists("Dinext Issue Transfer", {"ticket_id": str(ticket.name)})
        assert not frappe.db.exists("Dinext Helpdesk Intake", {"ticket_id": str(ticket.name)})
        assert not frappe.db.get_value("Task", task_name, "custom_linked_issue")

        task = frappe.get_doc("Task", task_name)
        task_share = {"share_doctype": "Task", "share_name": task_name, "user": "Administrator"}
        task_todo = {"reference_type": "Task", "reference_name": task_name, "allocated_to": "Administrator"}
        assert tag in task.get_tags()
        assert frappe.db.get_value("DocShare", task_share, "write")
        assert frappe.db.get_value("ToDo", task_todo, "status") == "Open"
        virtual_task.ticket_changed(ticket.reload())
        assert frappe.db.count("ToDo", task_todo) == 1
        assert frappe.db.count("DocShare", task_share) == 1
        assert frappe.db.count("Tag Link", {"document_type": "Task", "document_name": task_name, "tag": tag}) == 1
        ticket.remove_tag(tag)
        share.remove("HD Ticket", ticket.name, "Administrator")
        existing_todo.status = "Closed"
        existing_todo.save()
        assert tag not in task.reload().get_tags()
        assert not frappe.db.exists("DocShare", task_share)
        assert frappe.db.get_value("ToDo", task_todo, "status") == "Closed"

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

        check_status_sync(ticket, task_name, key)

        task.reload()
        task.add_tag(key)
        assert key in frappe.get_doc("HD Ticket", ticket.name).get_tags()
        frappe.get_doc("HD Ticket", ticket.name).remove_tag(key)
        assert key not in frappe.get_doc("Task", task_name).get_tags()

        share.add("Task", task_name, "Administrator", write=1, notify=0)
        ticket_share = {"share_doctype": "HD Ticket", "share_name": ticket.name, "user": "Administrator"}
        assert frappe.db.get_value("DocShare", ticket_share, "write")
        share.remove("Task", task_name, "Administrator")
        assert not frappe.db.exists("DocShare", ticket_share)

        todo = frappe.get_doc("ToDo", task_todo)
        todo.status = "Open"
        todo.save()
        ticket_todo = {"reference_type": "HD Ticket", "reference_name": ticket.name,
                       "allocated_to": "Administrator"}
        assert frappe.db.get_value("ToDo", ticket_todo, "status") == "Open"
        todo.status = "Closed"
        todo.save()
        assert frappe.db.get_value("ToDo", ticket_todo, "status") == "Closed"

        frappe.flags.in_test = True
        frappe.db.savepoint("native_delete")
        frappe.delete_doc("Task", task_name)
        assert not frappe.db.exists("HD Ticket", ticket.name)
        frappe.db.rollback(save_point="native_delete")

        parent = frappe.get_doc(doctype="Task", name=key + "-parent", project=key,
                                subject=key + " parent", status="Open", is_group=1,
                                exp_start_date=add_days(getdate(), -1), exp_end_date=add_days(due, 1))
        parent.db_insert()
        sibling = frappe.get_doc(doctype="Task", name=key + "-sibling", project=key,
                                 subject=key + " sibling", status="Open",
                                 exp_start_date=getdate(), exp_end_date=add_days(getdate(), 1))
        sibling.db_insert()
        parent.append("depends_on", {"task": task_name})
        parent.append("depends_on", {"task": sibling.name})
        parent.save()
        task = frappe.get_doc("Task", task_name)
        task.parent_task = parent.name
        task.save()
        assert {row.task for row in parent.reload().depends_on} == {task_name, sibling.name}

        frappe.delete_doc("HD Ticket", ticket.name)
        assert not frappe.db.exists("Task", task_name)
        assert [row.task for row in parent.reload().depends_on] == [sibling.name]
        assert frappe.db.exists("Task", sibling.name)
        assert frappe.db.exists("Issue", key)
    finally:
        frappe.flags.in_test = was_in_test
        frappe.flags.mute_emails = was_muted
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
