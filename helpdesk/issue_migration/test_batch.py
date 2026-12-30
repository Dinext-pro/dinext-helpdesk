"""End-to-end Frappe database acceptance, always rolled back."""
import itertools

import frappe

from . import runner
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    baseline = frappe.db.count("HD Ticket")
    try:
        runner.prepare()
        runner.prepare()
        keys = []
        combinations = itertools.product(
            ("Инцидент", "ЗНО", "ЗНИ"), ("Низкий", "Средний", "Высокий"),
            ("Open", "Replied", "On Hold", "Resolved", "Closed"))
        for kind, priority, status in combinations:
            key = seed()
            frappe.db.set_value("Issue", key, dict(issue_type=kind, priority=priority, status=status))
            keys.append(key)
        frappe.db.set_value("Issue", keys[-1], "issue_split_from", keys[0])
        frappe.db.set_value("Issue", keys[-1], "priority", "Urgent")
        try:
            runner.transfer(keys)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Site priority silently accepted")
        assert frappe.db.count("HD Ticket") == baseline
        frappe.db.set_value("Issue", keys[-1], "priority", "Высокий")
        result = runner.transfer(keys)
        assert len(set(result.values())) == 45
        assert runner.transfer(list(reversed(keys))) == result
        assert frappe.db.count("HD Ticket") == baseline + 45
        assert str(frappe.db.get_value("HD Ticket", result[keys[-1]], "ticket_split_from")) == result[keys[0]]
        for partial in (lambda: runner.rollback(keys[0]), lambda: runner.revert(keys[:-1])):
            try:
                partial()
            except frappe.ValidationError:
                pass
            else:
                raise AssertionError("Orphaned a split ticket")
            assert frappe.db.count("HD Ticket") == baseline + 45
        for key in keys:
            issue = frappe.get_doc("Issue", key)
            ticket = frappe.get_doc("HD Ticket", result[key])
            assert ticket.status == issue.status
            assert ticket.ticket_type == {"Инцидент": "Incident"}.get(issue.issue_type, issue.issue_type)
            assert ticket.priority == {"Низкий":"Low", "Средний":"Medium", "Высокий":"High"}[issue.priority]
            assert runner.reconcile(key)["ok"]
        runner.revert(keys)
        assert frappe.db.count("HD Ticket") == baseline
        assert not frappe.db.exists(runner.JOURNAL, {"source_id": ("in", keys)})
        archived_priority()
    finally:
        frappe.db.rollback()
    return dict(combinations=45, target_before=baseline, rolled_back=True)


def archived_priority():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    key = seed()
    seen = frappe.as_json(["Administrator"])
    frappe.db.set_value("Issue", key, {"priority": "Urgent", "_seen": seen}, update_modified=False)
    ticket = runner.apply(key, archive_unknown=True)
    assert not frappe.db.get_value("HD Ticket", ticket, "priority")
    assert frappe.db.get_value("HD Ticket", ticket, "_seen") == seen
    runner.move_links(key)
    try:
        runner.activate(key)
    except frappe.ValidationError as exc:
        assert "Unmapped: priority" in str(exc)
    else:
        raise AssertionError("Archived priority activated without approval")
    runner.activate(key, archive_unknown=True)
    subject = key + " corrected"
    assert frappe.db.get_value("HD Ticket", ticket, "feedback_rating") is None
    frappe.db.set_value("HD Ticket", ticket, {"subject": subject, "feedback_rating": 0, "idx": 1, "_seen": "[]"}, update_modified=False)
    assert runner.reverse_delta(key) == ["_seen", "subject"]
    runner.rollback(key)
    assert frappe.db.get_value("Issue", key, ["priority", "subject"]) == ("Urgent", subject)
    assert frappe.db.get_value("Issue", key, "_seen") == "[]"
