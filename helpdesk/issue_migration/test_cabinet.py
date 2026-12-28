"""Verify the saved multi-status filter and stable URL after a ToDo moves."""
import frappe

from .cabinet_widget import assigned_work, portal_access
from . import runner
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    _, read, readable_fields = portal_access()
    try:
        key = seed()
        name = runner.apply(key)
        runner.activate(key)
        for kind, ref in (("Issue", key), ("HD Ticket", name), ("HD Ticket", name)):
            frappe.get_doc(doctype="ToDo", status="Open", allocated_to=frappe.session.user,
                           description=key, date="2030-01-02", reference_type=kind, reference_name=ref).db_insert()

        def rows(statuses):
            return [row for row in assigned_work("Issue", read=read, readable_fields=readable_fields,
                    statuses=statuses) if row["name"] == key]

        assert len(rows([])) == 1
        # An assigned agent can see the deadline on their ToDo without reading HD SLA fields.
        def restricted(doctype):
            return set(readable_fields(doctype)) - {"resolution_by"}

        def limited_read(doctype, fields, filters):
            assert "resolution_by" not in fields
            return read(doctype, fields, filters)

        def assigned_dates():
            return [str(row["due"]) for row in assigned_work("Issue", read=limited_read, readable_fields=restricted,
                    statuses=["Open", "Replied"]) if row["name"] == key]

        assert assigned_dates() == ["2030-01-02"]
        frappe.db.set_value("ToDo", {"reference_type": "HD Ticket", "reference_name": name}, "date", None)
        frappe.db.set_value("HD Ticket", name, "resolution_by", "2030-01-04 10:00:00")
        assert not assigned_dates()
        assert str(rows([])[0]["due"]) == "2030-01-04"
        frappe.db.set_value("ToDo", {"reference_type": "HD Ticket", "reference_name": name}, "date", "2030-01-02")
        frappe.db.set_value("HD Ticket", name, {"status": "Resolved", "subject": key + " updated"})
        assert not rows([])
        items = rows(["Closed", "Resolved"])
        assert len(items) == 1 and items[0]["label"] == key + " updated"
        assert str(items[0]["due"]) == "2030-01-02"
        assert not rows(["unsupported"])
    finally:
        frappe.db.rollback()
    return True
