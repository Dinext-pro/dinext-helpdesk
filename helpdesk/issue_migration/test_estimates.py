"""F06/F13: approvals use the real calendar and keep their row identity on rollback."""
import frappe

from . import browser, runner


def setup():
    data = browser.seed()
    key, owner = data["key"], data["owner"]
    browser.make_agent(key)
    runner.rollback(key)
    role = frappe.db.get_value("Project Role", {}, "name")
    assert role and frappe.db.exists("Fiscal Year", "2026")
    frappe.db.set_value("Project Team Details", {"parent": key, "pt_participant": owner}, "pt_role", role)
    frappe.db.set_value("Issue", key, {"opening_date": "2026-01-28", "custom_expected_resolution_date": "2026-02-02"})
    frappe.get_doc(doctype="DocShare", share_doctype="Issue", share_name=key,
                   user=owner, read=1, write=1).db_insert()
    frappe.get_doc(doctype="Task", name=key, type="Issue", project=key, subject=key, owner=owner,
                   issue=key, status="Open", custom_linked_issue=key).db_insert()
    frappe.db.set_value("Task", key, "owner", owner)
    frappe.get_doc(doctype="DocShare", share_doctype="Task", share_name=key, user=owner, read=1).db_insert()
    frappe.db.set_value("Project", key, {"holiday_list": key, "custom_working_hours_on_date": key})
    frappe.get_doc(doctype="Holiday", parent=key, parenttype="Holiday List", parentfield="holidays",
                   holiday_date="2026-01-28").db_insert()
    frappe.get_doc(doctype="Working Hours Table", parent=key, parenttype="Working Hours",
                   parentfield="hours", wht_date="2026-01-29", wht_hours=4).db_insert()
    frappe.get_doc(doctype="Issue Estimations", name=key, parent=key, parenttype="Issue",
                   parentfield="estimations", idx=1, project_role=role, grade=0).db_insert()
    data.update(role=role, ticket=runner.apply(key))
    runner.move_links(key)
    runner.activate(key)
    return data


def run():
    browser.guard()
    from .project import context
    from .estimates import change
    try:
        data = setup()
        key, ticket, role = data["key"], data["ticket"], data["role"]
        frappe.set_user(data["owner"])
        result = context(frappe.get_doc("HD Ticket", ticket))
        assert result.get("can_edit_estimates") and result["roles"] == [role], (
            list(result), frappe.has_permission("Project", "read", doc=key),
            frappe.has_permission("Issue", "write", doc=key), frappe.has_permission("HD Ticket", "write", doc=ticket))
        version = result["estimate_version"]

        def save(version, **kwargs):
            return change(str(ticket), version, frappe.as_json(kwargs))

        def reject(version, **kwargs):
            try:
                save(version, **kwargs)
            except (frappe.ValidationError, frappe.PermissionError):
                return
            raise AssertionError("Invalid estimate accepted")

        reject(version, name=key, role=key, grade=2)
        reject(version, name=key, role=role, grade=-1)
        draft = save(version, name=key, role=role, grade=20)
        assert draft["estimations"][0]["grade"] == 20
        reject(version, name=key, role=role, grade=21)
        version = draft["estimate_version"]
        reject(version, name=key, remove=True)
        reject(version, name=key, role=role, grade=0)
        approved = save(version, name=key, role=role, grade=20, status="Согласовано")
        reject(version, name=key, role=role, grade=20, status="Согласовано")
        version = approved["estimate_version"]
        reject(version, name=key, remove=True)
        reject(version, name=key, role=role, grade=22)
        assert approved["estimations"][0]["status"] == "Согласовано"
        reject(version, role=role, grade=3, status="Согласовано")
        blank = save(version, role=role, grade=0, task=key)
        assert len(blank["estimations"]) == 2
        empty_id = blank["estimations"][1]["name"]
        clean = save(blank["estimate_version"], name=empty_id, remove=True)
        assert len(clean["estimations"]) == 1
        added = save(clean["estimate_version"], role=role, grade=5, task=key)
        draft_id = added["estimations"][1]["name"]
        version = added["estimate_version"]
        frappe.set_user(data["other"])
        reject(version, role=role, grade=10)
        frappe.set_user("Administrator")
        names = frappe.get_all("Project Work Efforts", filters={"pwe_project": key}, pluck="name")
        assert len(names) == 1
        plan = frappe.get_doc("Project Work Efforts", names[0])
        assert plan.pwe_task == key and plan.pwe_project_role == role
        assert [(r.pwea_month, r.pwea_plan, r.pwea_expected) for r in plan.pwe_amount] == [(1,12,12),(2,8,8)]
        assert not frappe.db.get_value("Issue Estimations", key, "grade")
        try:
            runner.rollback(key)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Unrestored estimate dropped")
        runner.reverse_delta(key)
        runner.rollback(key)
        rows = frappe.get_doc("Issue", key).estimations
        assert len(rows) == 2 and rows[0].name == key and rows[0].grade == 20 and rows[0].status == "Согласовано"
        assert rows[1].name == draft_id and rows[1].grade == 5 and rows[1].task == key
        assert rows[1].owner == rows[0].modified_by == data["owner"]
        assert frappe.get_doc("Project Work Efforts", names[0]).as_dict() == plan.as_dict()
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
