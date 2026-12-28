"""Keep the registered intake visible under the correct link in both directions."""
import frappe

from .cabinet_widget import deadlines
from . import browser, browser_cabinet_intake, cards


def run():
    browser.guard()
    try:
        data = browser_cabinet_intake.seed()
        for moved in (False, True):
            if moved:
                restored = browser_cabinet_intake.reverse(data["key"])["issue"]
            frappe.set_user(data["owner"])
            rows = deadlines("My Cabinet", dict(source="Issue", statuses=["Open"]))
            assert rows["counts"] == dict(overdue=0, today=1, upcoming=0)
            item, = rows["items"]
            report = cards.result("Запросов всего", details=True)
            assert report["value"] == len(report["rows"])
            assert not report["exportable"]
            assert not any(r.doctype == "HD Ticket" and r.name == data["native"] for r in report["rows"])
            entry, = [r for r in report["rows"] if r.subject == data["key"] + " portal"]
            assert entry.name == item["name"] and entry.doctype == item["doctype"]
            if not moved:
                assert item["doctype"] == "HD Ticket" and item["name"] == data["fresh"]
                assert item["url"] == "/helpdesk/my-tickets/" + data["fresh"]
            else:
                assert item["doctype"] == "Issue" and item["name"] == restored and "url" not in item
            assert not deadlines("My Cabinet", dict(statuses=["Replied"]))["items"]
            frappe.set_user(data["other"])
            assert not deadlines("My Cabinet", {})["items"]
            try:
                other = cards.result("Запросов всего", details=True)
            except frappe.PermissionError:
                pass
            else:
                assert not any(data["key"] in r.subject for r in other["rows"])
            frappe.set_user("Administrator")
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
