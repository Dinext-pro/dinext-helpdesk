"""Shared customer identity, collisions, retry and selective rollback."""
import frappe

from . import runner
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    try:
        keys = [seed(), seed()]
        name = keys[0]
        frappe.db.set_single_value("ERPNext HD Settings", "enabled", 0)
        frappe.get_doc(doctype="Customer", name=name, customer_name=name,
                       customer_type="Company").db_insert()
        for key in keys:
            frappe.db.set_value("Issue", key, "customer", name)
        frappe.get_doc(doctype="HD Customer", name=name, customer_name=name).db_insert()
        try:
            runner.transfer(keys)
        except frappe.ValidationError as exc:
            assert "explicit linking" in str(exc)
        else:
            raise AssertionError("Matched by name")
        frappe.db.set_value("HD Customer", name, "erpnext_customer", name)
        linked = runner.transfer(keys)
        assert all(frappe.db.get_value("HD Ticket", t, "customer") == name for t in linked.values())
        runner.revert(keys)
        assert frappe.db.exists("HD Customer", name)
        frappe.db.delete("HD Customer", {"name": name})
        imported = runner.transfer(keys)
        assert imported == runner.transfer(keys)
        assert frappe.db.get_value("HD Customer", name, "erpnext_customer") == name
        runner.revert(keys[:1])
        assert frappe.db.exists("HD Customer", name)
        runner.revert(keys[1:])
        assert not frappe.db.exists("HD Customer", name)
        assert frappe.db.exists("Customer", name)
    finally:
        frappe.db.rollback()
    return True
