"""F06. Edit both child tables with row-level access and restore them on rollback."""
import frappe

from . import browser, runner
from .issue_details import change
from .project import context
from .test_portal import denied


def run():
    browser.guard()
    try:
        data = browser.seed_issue_details()
        key, ticket, owner = data["key"], str(data["ticket"]), data["owner"]
        original_id, original_participant = data["identification"], data["participant"]
        kind = data["identification_type"]
        baseline = frappe.get_doc("Issue", key).as_dict()

        frappe.set_user(data["other"])
        denied(lambda: change(ticket, "identification", "", "{}"))
        frappe.set_user(owner)
        state = context(frappe.get_doc("HD Ticket", ticket))

        def edit(table, **values):
            return change(ticket, table, state["detail_versions"][table], frappe.as_json(values))

        revised = edit("identification", name=original_id, type=kind, code="corrected")
        assert revised["identification"][0]["code"] == "corrected"
        try:
            edit("identification", name=original_id, type=kind, code="stale")
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Stale row edit accepted")
        state = revised
        denied(lambda: edit("identification", type="Unsupported", code="new"))
        assert [row["name"] for row in state["participants"]] == [original_participant]
        denied(lambda: edit("participants", name=data["hidden_participant"], remove=True))
        state = edit("identification", type=kind, code="new")
        assert len(state["identification"]) == 2
        state = edit("participants", name=original_participant, remove=True)
        assert not state["participants"]
        state = edit("participants", type="User", role=state["participant_roles"][1], participant=owner)
        new_participant = state["participants"][0]["name"]
        assert new_participant != original_participant
        frappe.set_user("Administrator")
        assert frappe.get_doc("Issue", key).as_dict() == baseline
        assert not frappe.db.exists("Issue Participants", new_participant)
        try:
            runner.rollback(key)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Rollback dropped child edits")
        assert {"identification", "participants"} <= set(runner.reverse_delta(key))
        runner.rollback(key)
        issue = frappe.get_doc("Issue", key)
        assert [(r.idx, r.code) for r in issue.identification] == [(1, "corrected"), (2, "new")]
        assert issue.identification[0].name == original_id
        assert [(str(r.name), r.idx, r.participant, r.owner) for r in issue.participants] == [
            (data["hidden_participant"], 1, data["other"], "Administrator"), (new_participant, 2, owner, owner)]
        assert not frappe.db.exists("Issue Participants", original_participant)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        browser.invalidate_permissions()
    return True
