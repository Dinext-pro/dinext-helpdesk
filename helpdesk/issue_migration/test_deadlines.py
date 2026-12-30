"""T36. Exercise real Helpdesk calendars and the daily job in a rollback-only transaction."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from unittest.mock import patch

import frappe

from . import browser, runner
from .intake import INTAKE
from .mapping import project_values, shipped
from .test_site import seed


@contextmanager
def site_time(instant, timezone):
    from frappe.utils import data as clock

    convert = clock.convert_utc_to_system_timezone
    with patch.object(clock, "get_system_timezone", return_value=timezone), \
            patch.object(clock, "convert_utc_to_system_timezone", side_effect=lambda _: convert(instant)):
        yield clock.now_datetime()


def calendar(key):
    from helpdesk.helpdesk.doctype.hd_service_level_agreement import hd_service_level_agreement as clock

    holiday = frappe.new_doc("HD Service Holiday List")
    holiday.name = key
    holiday.db_insert()
    row = holiday.append("holidays", {"holiday_date": date(2026, 1, 5), "description": key})
    row.db_insert()
    sla = frappe.new_doc("HD Service Level Agreement")
    sla.holiday_list = key
    for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"):
        sla.append("support_and_resolution", dict(workday=day, start_time="09:00:00",
                   end_time="14:00:00" if day == "Friday" else "18:00:00",
                   break_start="12:00:00", break_end="13:00:00"))
    start = datetime(2026, 1, 2, 13, 30)
    for i, label in enumerate(shipped("priority")):
        priority = project_values({"priority": label})[0]["priority"]
        sla.append("priorities", dict(priority=priority, response_time=(3-i)*3600, resolution_time=(6-i)*3600))
        doc = frappe.new_doc("HD Ticket")
        doc.update(dict(priority=priority, service_level_agreement_creation=start,
                        status="Open", status_category="Open", total_hold_time=0))
        sla.handle_targets(doc)
        assert doc.response_by == datetime(2026, 1, 6, 11-i, 30)
        assert doc.resolution_by == datetime(2026, 1, 6, 15-i, 30)
        old = frappe._dict(status="Open")
        with patch.object(doc, "get_doc_before_save", return_value=old):
            doc.status, doc.status_category = "On Hold", "Paused"
            with patch.object(clock, "now_datetime", return_value=datetime(2026, 1, 2, 13, 45)):
                sla.set_hold_time(doc)
            assert doc.on_hold_since and not doc.resolution_by
            old.status = "On Hold"
            doc.status, doc.status_category = "Open", "Open"
            with patch.object(clock, "now_datetime", return_value=datetime(2026, 1, 6, 9, 45)):
                sla.set_hold_time(doc)
            assert not doc.on_hold_since and doc.total_hold_time == 3600
            sla.handle_targets(doc)
            assert doc.resolution_by == datetime(2026, 1, 6, 16-i, 30)
            doc.resolution_date = doc.resolution_by
            sla.set_resolution_time(doc)
            assert doc.resolution_time == (6-i)*3600


def run():
    browser.guard()
    from . import deadlines
    from helpdesk.helpdesk.doctype.hd_ticket.hd_ticket import close_tickets_after_n_days
    if frappe.db.count(runner.JOURNAL) or frappe.db.count(INTAKE) or frappe.db.get_single_value(
            "HD Settings", "auto_close_tickets"):
        frappe.throw("This test requires no registered migrations and native automatic closure disabled")
    flags = {k: frappe.flags.get(k) for k in ("in_test", "initial_sync", "mute_emails")}
    config = {k: frappe.conf.get(k) for k in ("dinext_issue_writer", "dinext_issue_auto_close_days", "pause_scheduler")}
    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        runner.prepare()
        key = seed()
        calendar(key)
        now = frappe.utils.now_datetime().replace(microsecond=0)
        boundary = now - timedelta(days=7)
        old = boundary - timedelta(seconds=1)
        resolved = seed()
        frappe.db.set_value("Issue", resolved, dict(status="Resolved", sla_resolution_date=old,
                            resolution_time=940, first_response_time=120, total_hold_time=60))
        historical = runner.apply(resolved)
        original = frappe.get_doc("HD Ticket", historical)
        assert original.resolution_date == old and original.resolution_time == 940
        assert original.first_response_time == 120 and original.total_hold_time == 60
        runner.activate(resolved)
        rows = []
        for source, modified, details in ((key, old, "Solved"), (seed(), boundary, "Solved"),
                                          (seed(), now, "Solved"), (seed(), old, "")):
            frappe.db.set_value("Issue", source, dict(status="Replied", resolution_details=details,
                                modified=modified), update_modified=False)
            name = runner.apply(source)
            runner.activate(source)
            assert frappe.db.get_value("HD Ticket", name, "modified") == modified
            rows.append(name)
        unrelated = frappe.get_doc(doctype="HD Ticket", subject=key, status="Replied", modified=old)
        unrelated.db_insert()
        frappe.conf.dinext_issue_writer = "helpdesk"
        from .portal import submit
        received = submit("issues", key, "New website ticket", "Средний", key)["name"]
        frappe.db.set_value("HD Ticket", received, dict(status="Replied", modified=old,
                            resolution_details="Solved"), update_modified=False)
        frappe.conf.dinext_issue_auto_close_days = 7
        job = frappe.db.get_value("Scheduled Job Type", {"method": deadlines.OLD_JOB})
        assert job
        with patch.object(deadlines, "now_datetime", return_value=now), \
                patch("frappe.utils.scheduler.is_scheduler_disabled", return_value=False):
            frappe.db.set_value("Scheduled Job Type", job, "stopped", 0)
            assert not deadlines.close_replied()
            frappe.db.set_value("Scheduled Job Type", job, "stopped", 1)
            target_job = frappe.db.get_value("Scheduled Job Type", {"method": deadlines.HD_JOB})
            assert target_job
            frappe.db.set_value("Scheduled Job Type", target_job, "stopped", 1)
            assert not deadlines.close_replied()
            frappe.db.set_value("Scheduled Job Type", target_job, "stopped", 0)
            frappe.conf.pause_scheduler = 1
            assert not deadlines.close_replied()
            frappe.conf.pause_scheduler = 0
            frappe.conf.dinext_issue_writer = "freeze"
            assert not deadlines.close_replied()
            frappe.conf.dinext_issue_writer = "helpdesk"
            frappe.conf.dinext_issue_auto_close_days = 0
            assert not deadlines.close_replied()
            frappe.conf.dinext_issue_auto_close_days = 7
            close_tickets_after_n_days()
            assert [frappe.db.get_value("HD Ticket", name, "status") for name in rows] == [
                "Closed", "Replied", "Replied", "Replied"]
            assert frappe.db.get_value("HD Ticket", unrelated.name, "status") == "Replied"
            assert frappe.db.get_value("HD Ticket", received, "status") == "Closed"
            assert frappe.db.get_value("HD Ticket", historical, "resolution_date") == old
            assert not deadlines.close_replied()
            reopened = frappe.get_doc("HD Ticket", rows[0])
            reopened.status = "Open"
            reopened.save()
            assert not frappe.db.get_value("HD Ticket", rows[0], "resolution_date")
            assert not deadlines.close_replied()
            reopened.status = "Closed"
            reopened.save()
        frappe.conf.dinext_issue_writer = "freeze"
        runner.reverse_delta(key)
        runner.rollback(key)
        assert frappe.db.get_value("Issue", key, "status") == "Closed"
    finally:
        frappe.flags.update(flags)
        frappe.conf.update(config)
        frappe.db.rollback()
    return True


def run_overdue():
    """T32/T60. Compare the save and scheduled paths at the site-local year boundary."""
    from . import project

    browser.guard()
    if not frappe.conf.mute_emails or frappe.db.count(runner.JOURNAL) or frappe.db.count(INTAKE):
        raise frappe.PermissionError

    def transfer(expected, resolution=""):
        key = seed()
        frappe.db.set_value("Issue", key, {"custom_expected_resolution_date": expected,
                                            "resolution_details": resolution}, update_modified=False)
        name = runner.apply(key)
        runner.activate(key)
        return key, name

    def flag(key):
        return frappe.db.get_value(runner.JOURNAL, key, "overdue")

    try:
        instant = datetime(2026, 12, 31, 20, 30)
        for timezone, local_day, overdue in (
            ("Asia/Yekaterinburg", date(2027, 1, 1), 1),
            ("America/Los_Angeles", date(2026, 12, 31), 0),
        ):
            key, name = transfer(date(2026, 12, 31))
            with site_time(instant, timezone) as local:
                assert local.date() == local_day
                ticket = frappe.get_doc("HD Ticket", name)
                ticket.subject = key + " saved"
                ticket.save()
                assert flag(key) == overdue

                frappe.db.set_value(runner.JOURNAL, key, "overdue", 0, update_modified=False)
                with patch.object(frappe.db, "set_value", wraps=frappe.db.set_value) as update:
                    project.refresh_deadlines()
                    project.refresh_deadlines()
                updates = [call for call in update.call_args_list if call.args[:2] == (runner.JOURNAL, key)]
                assert len(updates) == overdue
                assert flag(key) == overdue

        key, name = transfer(date(2000, 1, 1), "Confirmed resolution")
        previous_ticket = frappe.get_doc("HD Ticket", name)
        original = project.calculate
        closed = False

        def close_between_reads(snapshot, expected, previous, now):
            nonlocal closed
            if not closed and snapshot.status == "Open" and str(expected) == "2000-01-01":
                closed = True
                ticket = frappe.get_doc("HD Ticket", name)
                ticket.status = "Closed"
                ticket.save()
            return original(snapshot, expected, previous, now)

        with patch.object(project, "calculate", side_effect=close_between_reads):
            project.refresh_deadlines()
        assert closed and frappe.db.get_value("HD Ticket", name, "status") == "Closed"
        assert flag(key) == 0, "The hourly job marked a closed ticket overdue"
        project.update_planning(previous_ticket, {"custom_expected_resolution_date": "2000-01-02"})
        assert flag(key) == 0, "A date change used the stale status of a closed ticket"
        check_native_overdue()
    finally:
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True


def check_native_overdue():
    from . import browser_cabinet_intake, cards, project

    data = browser_cabinet_intake.seed()
    name = data["fresh"]
    expected = "2026-12-31"

    def plan(day):
        state = frappe.parse_json(frappe.db.get_value(INTAKE, name, "archive"))
        state.setdefault("planning", {})["custom_expected_resolution_date"] = day
        frappe.db.set_value(INTAKE, name, "archive", runner.encode(state), update_modified=False)

    def state():
        return frappe.parse_json(frappe.db.get_value(INTAKE, name, "archive"))

    def overdue_cards():
        filters = [("project", "=", data["key"]), ("custom_is_overdue", "=", 1)]
        return {row.name for row in cards.issue_rows(filters) if row.doctype == "HD Ticket"}

    plan(expected)
    frappe.db.set_value("HD Ticket", name, "resolution_by", None, update_modified=False)
    with site_time(datetime(2026, 12, 31, 20, 30), "Asia/Yekaterinburg"):
        ticket = frappe.get_doc("HD Ticket", name)
        assert project.context(ticket)["overdue"] == 1
        project.refresh_deadlines()
        assert state()["overdue"] == 1
        assert name in overdue_cards() and data["native"] not in overdue_cards()

        plan("2027-01-02")
        project.refresh_deadlines()
        assert state()["overdue"] == 1
        ticket.status = "Resolved"
        ticket.resolution_details = "Confirmed resolution"
        ticket.save()
        assert state()["overdue"] == 0
        assert name not in overdue_cards()

        plan(expected)
        ticket.reload()
        ticket.status = "Open"
        ticket.save()
        assert state()["overdue"] == 1
        issue = browser_cabinet_intake.reverse(data["key"])["issue"]
        restored = frappe.get_doc("Issue", issue)
        assert str(restored.custom_expected_resolution_date) == expected and restored.custom_is_overdue


def run_historical_dates():
    """T22. Preserve the source values through import, retry, activation and rollback."""
    browser.guard()
    source_start = datetime(2024, 12, 31, 21, 30, 5)
    target_names = {"sla_resolution_by": "resolution_by", "sla_resolution_date": "resolution_date"}
    try:
        for status in shipped("status"):
            key = seed()
            final = status in ("Resolved", "Closed")
            responded = status != "Open"
            historical = {
                "creation": source_start - timedelta(days=1),
                "modified": source_start + timedelta(hours=12),
                "opening_date": source_start.date(),
                "opening_time": source_start.time(),
                "first_responded_on": source_start + timedelta(minutes=17) if responded else None,
                "first_response_time": 1020 if responded else None,
                "avg_response_time": 1510 if responded else None,
                "response_by": source_start + timedelta(hours=2),
                "sla_resolution_by": None if status == "On Hold" else source_start + timedelta(hours=10),
                "sla_resolution_date": source_start + timedelta(hours=3) if final else None,
                "resolution_time": 8700 if final else None,
                "user_resolution_time": 9810 if final else None,
                "on_hold_since": source_start + timedelta(hours=2) if status == "On Hold" else None,
                "total_hold_time": 2100 if final or status == "On Hold" else 0,
                "service_level_agreement_creation": source_start,
            }
            frappe.db.set_value("Issue", key, {**historical, "status": status}, update_modified=False)
            source = frappe.db.get_value("Issue", key, list(historical), as_dict=True)
            expected = {target_names.get(field, field): value for field, value in source.items()}

            with site_time(datetime(2026, 12, 31, 20, 30), "Asia/Yekaterinburg"):
                name = runner.apply(key)
                assert frappe.db.get_value("HD Ticket", name, list(expected), as_dict=True) == expected
            with site_time(datetime(2027, 1, 3, 9, 0), "America/Los_Angeles"):
                assert runner.apply(key) == name
                runner.activate(key)
                assert frappe.db.get_value("HD Ticket", name, list(expected), as_dict=True) == expected
                runner.rollback(key)
                assert frappe.db.get_value("Issue", key, list(historical), as_dict=True) == source
    finally:
        frappe.db.rollback()
    return True
