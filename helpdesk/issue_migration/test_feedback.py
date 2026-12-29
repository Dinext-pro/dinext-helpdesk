"""Synthetic rollback and reimport of an accepted Helpdesk rating."""

import frappe

from . import feedback, runner
from .test_lifecycle import rejected
from .test_site import seed


def run():
    runner.operator()
    try:
        key = seed()
        option = key + "-feedback"
        frappe.get_doc(doctype="HD Ticket Feedback Option", name=option, label=option, rating=0.8).db_insert()
        ticket = runner.apply(key)
        runner.move_links(key)
        runner.activate(key)
        fields = {"feedback": option, "feedback_rating": 0.8, "feedback_extra": "Спасибо за помощь."}
        filters = {"ref_doctype": "Issue", "docname": key}
        original_key = frappe.db.get_value(runner.TICKET, ticket, "key")
        frappe.db.set_value(runner.TICKET, ticket, {**fields, "feedback_rating": 1.2}, update_modified=False)
        rejected(lambda: runner.reverse_delta(key))
        frappe.db.set_value(runner.TICKET, ticket, {**fields, "key": "unmapped"}, update_modified=False)
        rejected(lambda: runner.reverse_delta(key))
        assert not frappe.db.exists("Version", filters)
        frappe.db.set_value(runner.TICKET, ticket, "key", original_key, update_modified=False)
        rejected(lambda: runner.rollback(key))
        runner.reverse_delta(key)
        runner.rollback(key)
        audit = frappe.parse_json(frappe.db.get_value("Version", filters, "data"))["dinext_helpdesk"]
        assert audit["feedback"] == fields and audit["ticket"] == ticket

        again = runner.apply(key)
        assert again != ticket
        runner.move_links(key)
        runner.activate(key)
        assert feedback.values(frappe.get_doc(runner.TICKET, again)) == fields
        runner.reverse_delta(key)
        runner.rollback(key)
        assert frappe.db.count("Version", filters) == 1

        frappe.db.delete("HD Ticket Feedback Option", {"name": option})
        again = runner.apply(key)
        assert feedback.values(frappe.get_doc(runner.TICKET, again)) == {**fields, "feedback": None}
        assert frappe.parse_json(frappe.db.get_value("Version", filters, "data"))["dinext_helpdesk"] == audit
        runner.rollback(key)
    finally:
        frappe.db.rollback()
    return True
