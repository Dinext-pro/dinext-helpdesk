"""Check the real provider under both users before and after moving the assignments."""
import frappe

from .cabinet_widget import deadlines
from . import browser, browser_cabinet


def run():
    browser.guard()
    try:
        data = browser_cabinet.seed()
        key = data["key"]

        def check(phase):
            frappe.set_user(data["owner"])
            try:
                for statuses in ([], ["Working", "Replied"]):
                    rows = deadlines("My Cabinet", dict(statuses=statuses))
                    dates = data["dates"][1:] if statuses else data["dates"]
                    labels = [key + " today", key + " " + phase]
                    if not statuses:
                        labels.insert(0, key + " late")
                    assert [item["label"] for item in rows["items"]] == labels, [
                        item["label"].replace(key, "fixture") if key in item["label"] else "other"
                        for item in rows["items"]]
                    assert [str(item["due"]) for item in rows["items"]] == dates
                    assert rows["counts"] == dict(overdue=int(not statuses), today=1, upcoming=1)
                frappe.set_user(data["other"])
                other = deadlines("My Cabinet", dict(statuses=["Replied"]))
                assert not any(item["name"] == key for item in other["items"])
            finally:
                frappe.set_user("Administrator")

        check("request")
        browser_cabinet.transfer(key)
        check("updated")
        assert browser_cabinet.reverse(key) == key + " updated"
        check("updated")
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
