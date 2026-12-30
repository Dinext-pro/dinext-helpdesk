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
        verify_email_receipts()
    finally:
        frappe.db.rollback()
    return True


def verify_email_receipts():
    issue = seed()
    frappe.db.set_value("Issue", issue, {"status": "Closed", "resolution_details": "Work accepted"})
    ticket = runner.apply(issue)
    runner.move_links(issue)
    runner.activate(issue)
    key = frappe.db.get_value(runner.TICKET, ticket, "key")
    review = {"feedback_rating": 0.6, "feedback_extra": "Спасибо за ответ."}
    frappe.set_user("Guest")
    try:
        receipt = frappe.get_doc(doctype=feedback.EMAIL_FEEDBACK, key=key, **review).insert(ignore_permissions=True)
    finally:
        frappe.set_user("Administrator")
    assert str(receipt.ticket) == ticket

    invalid = frappe.get_doc(doctype=feedback.EMAIL_FEEDBACK, ticket=ticket)
    invalid.db_insert()
    runner.reverse_delta(issue)
    rejected(lambda: runner.rollback(issue))
    assert str(frappe.db.get_value(feedback.EMAIL_FEEDBACK, receipt.name, "ticket")) == ticket
    frappe.db.delete(feedback.EMAIL_FEEDBACK, {"name": invalid.name})
    runner.rollback(issue)
    assert not frappe.db.get_value(feedback.EMAIL_FEEDBACK, receipt.name, "ticket")
    assert feedback.snapshot(issue)["email_feedback_receipts"] == [receipt.name]
    audit = frappe.get_all("Version", filters={"ref_doctype": "Issue", "docname": issue}, pluck="data")
    assert all(key not in data for data in audit)

    again = runner.apply(issue)
    assert runner.apply(issue) == again and runner.reconcile(issue)["ok"]
    receipt.reload()
    assert str(receipt.ticket) == again and receipt.key == key
    assert all(receipt.get(field) == value for field, value in review.items())
    new_key = frappe.db.get_value(runner.TICKET, again, "key")
    assert new_key and new_key != key
    runner.move_links(issue)
    runner.activate(issue)
    frappe.set_user("Guest")
    try:
        rejected(lambda: frappe.get_doc(doctype=feedback.EMAIL_FEEDBACK, key=new_key, **review)
                 .insert(ignore_permissions=True))
    finally:
        frappe.set_user("Administrator")
    assert frappe.db.count(feedback.EMAIL_FEEDBACK, {"ticket": again}) == 1
    runner.rollback(issue)
    assert not frappe.db.get_value(feedback.EMAIL_FEEDBACK, receipt.name, "ticket")
    assert feedback.snapshot(issue)["email_feedback_receipts"] == [receipt.name]

    # A missing original receipt must be resolved before creating a replacement ticket.
    frappe.db.delete(feedback.EMAIL_FEEDBACK, {"name": receipt.name})
    rejected(lambda: runner.apply(issue))
    assert not frappe.db.exists(runner.JOURNAL, issue)
