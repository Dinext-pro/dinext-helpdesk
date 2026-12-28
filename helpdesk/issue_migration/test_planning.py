"""Manual deadlines update only workload rows that inherit their dates."""
import frappe

from . import runner
from .project import set_expected_date, set_work_field, workload_task_from_ticket
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    try:
        key = seed()
        date = "2030-01-10"
        frappe.db.set_value("Issue", key, "custom_expected_resolution_date", date)
        frappe.get_doc(doctype="Task", name=key, subject=key, project=key, type="Issue",
                       custom_linked_issue=key,
                       status="Open", exp_start_date="2030-01-01", exp_end_date=date).db_insert()
        kind = "Project Workload Assignment"
        for flag in (0, 1):
            frappe.get_doc(doctype=kind, name=key + str(flag), user="Administrator", task=key,
                           role="Консультант", date_from="2030-01-01", date_to=date,
                           task_dates=flag, workload="В рабочих часах", wl_value=10).db_insert()
        name = runner.apply(key)
        runner.activate(key)
        assert workload_task_from_ticket(name)["name"] == key
        frappe.set_user("Guest")
        try:
            workload_task_from_ticket(name)
        except frappe.PermissionError:
            pass
        else:
            raise AssertionError("A guest received an internal workload task")
        finally:
            frappe.set_user("Administrator")
        frappe.db.set_value("Task", key, {"type": None, "issue": key, "custom_linked_issue": None},
                            update_modified=False)
        assert workload_task_from_ticket(name) is None
        new_date = "2030-01-14"
        result = set_expected_date(name, new_date, date)
        assert str(result["expected"]) == new_date
        assert str(frappe.db.get_value(kind, key + "1", "date_to")) == new_date
        assert str(frappe.db.get_value(kind, key + "0", "date_to")) == date
        frappe.db.set_value("Task", key, {"type": "Issue", "issue": None, "custom_linked_issue": key},
                            update_modified=False)
        project = frappe.get_doc("Project", key)
        project.append("custom_issue_setting", {"issue_type": "Инцидент", "enable_virtual_task": 1}).db_insert()
        virtual_date = "2030-01-16"
        assert str(set_expected_date(name, virtual_date, new_date)["expected"]) == virtual_date
        assert str(frappe.db.get_value("Task", key, "exp_end_date")) == virtual_date
        assert str(frappe.db.get_value(kind, key + "1", "date_to")) == virtual_date
        assert str(frappe.db.get_value(kind, key + "0", "date_to")) == date
        point = next(p for p in result["story_options"] if p != result["story_points"])
        old = result["story_points"] or ""
        result = set_work_field(str(name), "custom_story_point", point, old)
        assert result["story_points"] == point
        assert frappe.db.get_value("Task", key, "story_point") == point
        for field, value, previous in (("custom_story_point", "", old),
                                        ("custom_story_point", key, point),
                                        ("custom_include", "5", str(result["include"])),
                                        ("project", key, "")):
            try:
                set_work_field(str(name), field, value, previous)
            except (frappe.PermissionError, frappe.ValidationError):
                continue
            raise AssertionError("Invalid or stale planning edit accepted")
        include = 1 - result["include"]
        assert set_work_field(str(name), "custom_include", str(include), str(result["include"]))["include"] == include
        assert frappe.db.get_value("Task", key, "custom_include") == include
        try:
            set_expected_date(name, "2030-01-15", date)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Stale deadline overwrote the accepted one")
        for operation in (runner.deactivate, runner.rollback):
            try:
                operation(key)
            except frappe.ValidationError:
                pass
            else:
                raise AssertionError("Dropped accepted project changes")
        runner.reverse_delta(key)
        runner.rollback(key)
        assert str(frappe.db.get_value("Issue", key, "custom_expected_resolution_date")) == virtual_date
        assert frappe.db.get_value("Issue", key, ["custom_story_point", "custom_include"]) == (point, include)
    finally:
        frappe.db.rollback()
    return True
