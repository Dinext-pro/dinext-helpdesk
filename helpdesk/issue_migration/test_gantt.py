"""Verify both ends of the virtual task pair on the main site."""
import frappe

from . import runner
from .project import context
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    from dinext_project_tasks_gantt.virtual_task.helpers import mirror_target_for_issue_or_task as mirror
    from dinext_project_tasks_gantt.virtual_task.sync.task_to_issue import sync_virtual_task_to_issue

    try:
        key = seed()
        task = frappe.get_doc(doctype="Task", name=key + "-v", type="Issue", custom_linked_issue=key,
                              subject=key, project=key, status="Open", priority="High")
        task.db_insert()
        assert mirror("Task", task.name) == ("Issue", key)
        name = runner.apply(key)
        runner.activate(key)
        assert mirror("HD Ticket", name) == ("Task", task.name)
        assert mirror("Task", task.name) == ("HD Ticket", name)
        assert mirror("Issue", key) == (None, None)
        task = frappe.get_doc("Task", task.name)
        task.load_doc_before_save()
        task.exp_end_date = "2030-01-01"
        sync_virtual_task_to_issue(task)
        ticket = frappe.get_doc("HD Ticket", name)
        assert str(context(ticket)["expected"]) == "2030-01-01"
        assert not frappe.db.get_value("Issue", key, "custom_expected_resolution_date")
        task.priority = "Urgent"
        try:
            sync_virtual_task_to_issue(task)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Unexpected priority accepted")
        runner.reverse_delta(key)
        runner.rollback(key)
        assert str(frappe.db.get_value("Issue", key, "custom_expected_resolution_date")) == "2030-01-01"
        assert mirror("Task", task.name) == ("Issue", key)
        check_virtual_task_created_after_transfer()
        check_status_from_task()
    finally:
        frappe.db.rollback()
    return True


def check_status_from_task():
    from .test_lifecycle import rejected

    key = seed()
    task = frappe.get_doc(doctype="Task", name=key + "-v", type="Issue", custom_linked_issue=key,
                          subject=key, project=key, status="Open", priority="High")
    task.db_insert()
    name = runner.apply(key)
    runner.activate(key)

    def change(status):
        task.reload()
        task.status = status
        task.save()

    def refuse(status, prior_task, prior_ticket):
        frappe.db.savepoint("task_status_change")
        try:
            rejected(lambda: change(status))
            assert frappe.db.get_value("Task", task.name, "status") == prior_task
            assert frappe.db.get_value("HD Ticket", name, "status") == prior_ticket
        finally:
            frappe.db.rollback(save_point="task_status_change")

    for task_status, ticket_status in (("Working", "Replied"), ("Cancelled", "On Hold"), ("Open", "Open")):
        change(task_status)
        assert frappe.db.get_value("HD Ticket", name, "status") == ticket_status
    refuse("Pending Review", "Open", "Open")
    ticket = frappe.get_doc("HD Ticket", name)
    ticket.resolution_details = "Verified from Task"
    ticket.save()
    child = frappe.get_doc(doctype="Task", name=key + "-child", project=key, issue=key,
                           subject=key + " child", status="Pending Review")
    child.db_insert()
    change("Pending Review")
    assert frappe.db.get_value("HD Ticket", name, "status") == "Resolved"
    assert frappe.db.get_value("HD Ticket", name, "resolution_date")
    refuse("Completed", "Pending Review", "Resolved")
    frappe.db.set_value("Task", child.name, "status", "Completed")
    change("Completed")
    assert frappe.db.get_value("HD Ticket", name, "status") == "Closed"
    change("Open")
    assert not frappe.db.get_value("HD Ticket", name, "resolution_date")
    assert frappe.db.get_value("Issue", key, "status") == "Open"
    change("Completed")
    runner.reverse_delta(key)
    runner.rollback(key)
    assert frappe.db.get_value("Issue", key, ["status", "resolution_details"]) == ("Closed", "Verified from Task")


def check_virtual_task_created_after_transfer():
    key = seed()
    issue = frappe.get_doc("Issue", key)
    issue.add_tag(key)
    parent = frappe.get_doc(doctype="Task", name=key + "-parent", project=key,
                            subject=key + " parent", status="Open", is_group=1)
    parent.db_insert()
    child = frappe.get_doc(doctype="Task", name=key + "-child", project=key,
                           subject=key + " child", status="Open", issue=key)
    child.db_insert()
    frappe.get_doc(doctype="ToDo", name=key, reference_type="Issue", reference_name=key,
                   allocated_to="Administrator", status="Open", priority="High",
                   date="2030-01-03", description=key).db_insert()
    frappe.get_doc(doctype="DocShare", name=key, share_doctype="Issue", share_name=key,
                   user="Administrator", read=1).db_insert()
    ticket = runner.apply(key)
    runner.move_links(key)
    runner.activate(key)
    original_share = frappe.get_doc("DocShare", key).as_dict()
    doc = frappe.get_doc("HD Ticket", ticket)
    doc.subject = key + " without a virtual task"
    doc.save()
    link = {"type": "Issue", "custom_linked_issue": key}
    assert not frappe.db.exists("Task", link)

    project = frappe.get_doc("Project", key)
    project.append("custom_issue_setting", {
        "issue_type": "Инцидент", "enable_virtual_task": 1, "parent_task": parent.name,
    }).db_insert()
    doc.subject = key + " with a virtual task"
    doc.save()
    task = frappe.db.get_value("Task", link)
    assert task
    assert frappe.db.get_value("Task", task, "parent_task") == parent.name
    child.reload()
    assert child.parent_task == task and not child.issue and child.type != "Issue"
    parent.reload()
    assert [row.task for row in parent.depends_on].count(task) == 1
    todo = {"reference_type": "Task", "reference_name": task, "allocated_to": "Administrator"}
    mirrored = frappe.db.get_value("ToDo", todo, ["priority", "date"], as_dict=True)
    assert mirrored and mirrored.priority == "High" and str(mirrored.date) == "2030-01-03"
    tag = {"document_type": "Task", "document_name": task, "tag": key}
    share = {"share_doctype": "Task", "share_name": task, "user": "Administrator"}
    doc.reload()
    doc.subject = key + " updated virtual task"
    doc.status = "Replied"
    doc.priority = "Medium"
    doc.save()
    assert frappe.db.count("Task", link) == 1
    assert [frappe.db.count(kind, filters) for kind, filters in (
        ("ToDo", todo), ("Tag Link", tag), ("DocShare", share),
    )] == [1, 1, 1]
    assert frappe.db.get_value("Task", task, ["status", "priority"]) == ("Working", "Medium")
    assert frappe.get_doc("DocShare", key).as_dict() == original_share
    ticket_tag = {"document_type": "HD Ticket", "document_name": ticket, "tag": key}
    frappe.db.savepoint("tag_row")
    frappe.db.delete("Tag Link", ticket_tag)
    try:
        runner.reverse_delta(key)
    except frappe.ValidationError:
        pass
    else:
        raise AssertionError("Missing tag accepted while it was still present in the index")
    finally:
        frappe.db.rollback(save_point="tag_row")
    doc.remove_tag(key)
    assert not frappe.db.exists("Tag Link", ticket_tag)
    assert not frappe.db.exists("Tag Link", tag)
    runner.reverse_delta(key)
    runner.rollback(key)
    assert frappe.db.get_value("Issue", key, "subject") == doc.subject
    assert frappe.db.get_value("ToDo", key, "reference_type") == "Issue"
    assert key not in frappe.get_doc("Issue", key).get_tags()
    assert not frappe.db.exists("Tag Link", {"document_type": "Issue", "document_name": key, "tag": key})
