"""A transferred ToDo controls group membership without changing the original Issue."""
import frappe

from . import assignment, runner
from .project import context
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    try:
        key = seed()
        frappe.db.set_value("Issue", key, "custom_is_new", 1)
        name = runner.apply(key)
        runner.activate(key)
        ticket = frappe.get_doc("HD Ticket", name)
        user = key.lower() + "@example.invalid"
        groups = [key + "-1", key + "-2"]
        for group in groups:
            frappe.get_doc(doctype="User Group", name=group, user_group_name=group).db_insert()
            frappe.get_doc(doctype="User Group Member", parent=group, parenttype="User Group",
                           parentfield="user_group_members", user=user).db_insert()
        todo = frappe.get_doc(doctype="ToDo", name=key, status="Open", allocated_to=user,
                              description=key, reference_type="HD Ticket", reference_name=name)
        todo.db_insert()
        todo.update_in_reference()
        assignment.sync(todo)
        assignment.sync(todo)
        details = context(ticket)
        assert details["groups"] == groups and not details["is_new"]
        assert frappe.db.get_value("Issue", key, "custom_is_new") == 1
        peer = key.lower() + "-second@example.invalid"
        frappe.get_doc(doctype="User Group Member", parent=groups[0], parenttype="User Group",
                       parentfield="user_group_members", user=peer).db_insert()
        second = frappe.get_doc(doctype="ToDo", name=key + "-second", status="Open", allocated_to=peer,
                                description=key, reference_type="HD Ticket", reference_name=name)
        second.db_insert()
        second.update_in_reference()
        assignment.sync(second)
        todo.status = "Closed"
        todo.db_update()
        todo.update_in_reference()
        assignment.sync(todo)
        assert context(ticket)["groups"] == groups[:1]
        second.status = "Cancelled"
        second.db_update()
        second.update_in_reference()
        assignment.sync(second)
        assert context(ticket)["groups"] == []
        todo.status = "Open"
        todo.db_update()
        todo.update_in_reference()
        assignment.sync(todo)
        runner.reverse_delta(key)
        runner.rollback(key)
        source = frappe.get_doc("Issue", key)
        assert not source.custom_is_new
        assert [r.user_group for r in source.custom_z_user_group] == groups
        assert frappe.parse_json(source.get("_assign")) == [user]
        assert frappe.db.get_value("ToDo", key, "reference_type") == "Issue"
    finally:
        frappe.db.rollback()
    return True
