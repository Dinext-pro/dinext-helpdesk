"""Server acceptance for activated pairs, using rollback-only synthetic documents."""
import frappe

from . import runner
from .test_site import seed


def rejected(fn):
    try:
        fn()
    except frappe.ValidationError:
        return
    raise AssertionError("Unsafe transition allowed")


def verify_link_writes(issue, ticket, project):
    savepoint = "helpdesk_related_writes"
    previous_writer = frappe.conf.get("dinext_issue_writer")
    frappe.db.savepoint(savepoint)
    try:
        for kind, key, phases in (
            ("Issue", issue, ("freeze", "helpdesk")),
            ("HD Ticket", ticket, ("freeze", "issue")),
        ):
            todo = frappe.get_doc(doctype="ToDo", reference_type=kind, reference_name=key,
                                  description="Acceptance", status="Open")
            todo.db_insert()
            for phase in phases:
                frappe.conf.dinext_issue_writer = phase
                todo.reload()
                todo.update({"reference_type": "Project", "reference_name": project})
                rejected(lambda: todo.save(ignore_permissions=True))
                assert frappe.db.get_value("ToDo", todo.name, "reference_type") == kind

        communication = frappe.get_doc(doctype="Communication", reference_doctype="Issue",
                                       reference_name=issue, content="Acceptance")
        communication.db_insert()
        attachment = frappe.get_doc(doctype="File", file_name="migration-test.txt",
                                    attached_to_doctype="Communication", attached_to_name=communication.name)
        attachment.db_insert()
        attachment.load_doc_before_save()
        attachment.update({"attached_to_doctype": "Project", "attached_to_name": project})
        frappe.conf.dinext_issue_writer = "freeze"
        rejected(lambda: attachment.run_method("before_validate"))

        allowed = frappe.get_doc(doctype="ToDo", reference_type="Project", reference_name=project,
                                 description="Normal work during freeze", status="Open")
        allowed.db_insert()
        allowed.description = "Updated"
        allowed.save(ignore_permissions=True)
        assert frappe.db.get_value("ToDo", allowed.name, "description") == "Updated"
    finally:
        frappe.db.rollback(save_point=savepoint)
        if previous_writer is None:
            frappe.conf.pop("dinext_issue_writer", None)
        else:
            frappe.conf.dinext_issue_writer = previous_writer


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    previous_writer = frappe.conf.get("dinext_issue_writer")
    try:
        key = seed()
        name = runner.apply(key)
        issue = frappe.get_doc("Issue", key)
        ticket = frappe.get_doc("HD Ticket", name)
        untracked = seed()
        frappe.conf.dinext_issue_writer = "issue"
        for old, new, merge in ((key, key + "-rename", False),
                                (key, untracked, True), (untracked, key, True)):
            rejected(lambda: frappe.rename_doc("Issue", old, new, merge=merge, rebuild_search=False))
        assert runner.reconcile(key)["ok"]
        frappe.conf.dinext_issue_writer = "freeze"
        rejected(lambda: frappe.rename_doc("Issue", untracked, untracked + "-rename", rebuild_search=False))
        assert frappe.db.exists("Issue", untracked)
        frappe.conf.dinext_issue_writer = previous_writer
        runner.activate(key)
        rejected(lambda: frappe.rename_doc("Issue", key, key + "-rename", rebuild_search=False))
        assert runner.destination(key) == "/helpdesk/tickets/" + name
        verify_link_writes(key, name, key)
        from .project import context, refresh_deadlines, set_resolution
        assert context(ticket)["issue"] == key
        assert context(ticket)["project"] == key
        original = context(ticket)["resolution"]
        assert original["editable"] and not original["value"]
        saved = set_resolution(name, "<p><strong>Solved</strong></p><script>test()</script>", original["revision"])
        value = saved["resolution"]["value"]
        assert "<strong>Solved</strong>" in value and "<script" not in value
        try:
            set_resolution(name, "Stale", original["revision"])
        except frappe.TimestampMismatchError:
            pass
        else:
            raise AssertionError("A stale resolution overwrote the current one")
        assert frappe.db.get_value("HD Ticket", name, "resolution_details") == value
        set_resolution(name, "", saved["resolution"]["revision"])
        ticket.reload()
        frappe.db.set_value("HD Ticket", name, "resolution_by", "2001-01-01 00:00:00")
        refresh_deadlines()
        assert frappe.db.get_value(runner.JOURNAL, key, "overdue") == 1
        frappe.db.set_value("HD Ticket", name, "status", "Resolved")
        refresh_deadlines()
        assert frappe.db.get_value(runner.JOURNAL, key, "overdue") == 0
        rejected(lambda: issue.run_method("before_validate"))
        rejected(lambda: issue.run_method("on_trash"))
        ticket.status = "Resolved"
        rejected(lambda: ticket.run_method("before_save"))
        ticket.resolution_details = "<p>&nbsp;</p>"
        rejected(lambda: ticket.run_method("before_save"))
        ticket.resolution_details = "Solved"
        frappe.get_doc(doctype="Task", name=key, issue=key, subject=key, status="Open").db_insert()
        assert [t.name for t in context(ticket)["tasks"]] == [key]
        rejected(lambda: ticket.run_method("before_save"))
        frappe.db.set_value("Task", key, "status", "Pending Review")
        ticket.run_method("before_save")
        ticket.status = "Closed"
        rejected(lambda: ticket.run_method("before_save"))
        frappe.db.set_value("Task", key, "status", "Completed")
        frappe.db.set_value("Project", key, "is_active", "No")
        rejected(lambda: ticket.run_method("before_save"))
        frappe.db.set_value("Project", key, "is_active", "Yes")
        ticket.run_method("before_save")
        if frappe.get_meta("Task").has_field("custom_linked_issue"):
            frappe.get_doc(doctype="Task", name=key + "-v", type="Issue", subject=key,
                           custom_linked_issue=key, status="Open").db_insert()
            frappe.db.set_value("Task", key, {"issue": None, "parent_task": key + "-v"})
            frappe.get_doc(doctype="Task", name=key + "-leaf", parent_task=key,
                           subject=key, status="Open").db_insert()
            rejected(lambda: ticket.run_method("before_save"))
            frappe.db.set_value("Task", key + "-leaf", "status", "Completed")
            ticket.run_method("before_save")
        rejected(lambda: runner.deactivate(key))
        runner.reverse_delta(key)
        issue.run_method("before_validate")
    finally:
        frappe.conf.dinext_issue_writer = previous_writer
        frappe.db.rollback()
    return True
