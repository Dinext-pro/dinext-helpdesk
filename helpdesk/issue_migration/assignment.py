"""Re-use the Projects assignment rule without writing to a frozen Issue."""
import frappe

from .runner import JOURNAL, encode


def initial(issue):
    from .internal import historical
    state = {"groups": [row.user_group for row in issue.get("custom_z_user_group") or []],
             "is_new": issue.get("custom_is_new") or 0}
    if info := historical(issue):
        state["internal"] = info
    return state


def sync(doc, method=None):
    if (doc.reference_type != "HD Ticket" or not doc.reference_name or
            frappe.flags.in_install or frappe.flags.in_migrate or
            "dinext_projects" not in frappe.get_installed_apps() or not frappe.db.exists("DocType", JOURNAL)):
        return
    pair = frappe.db.get_value(JOURNAL, {"ticket_id": str(doc.reference_name), "active": 1},
                               ["name", "source_id", "assignment_state"], as_dict=True, for_update=True)
    if pair:
        state = (frappe.parse_json(pair.assignment_state) if pair.assignment_state else
                 initial(frappe.get_doc("Issue", pair.source_id)))
    else:
        from .intake import INTAKE
        if not frappe.db.exists("DocType", INTAKE):
            return
        entry = frappe.db.get_value(INTAKE, {"ticket_id": str(doc.reference_name),
                                    "issue": ["is", "not set"]}, ["name", "archive"], as_dict=True, for_update=True)
        if not entry:
            return
        proof = frappe.parse_json(entry.archive)
        if not proof.get("split", proof).get("internal"):
            return
        state = proof.setdefault("assignment", {"groups": [], "is_new": 1})
    from dinext_projects.issue_assignment import _groups_for_users

    users = frappe.get_all("ToDo", filters={"reference_type": "HD Ticket",
                           "reference_name": doc.reference_name, "status": "Open"}, pluck="allocated_to")
    groups = _groups_for_users(users)
    if method == "after_delete" or doc.status in ("Closed", "Cancelled"):
        known = set(frappe.get_all("User Group", filters={"name": ["in", state["groups"]]},
                                   pluck="name")) if state["groups"] else set()
        state["groups"] = [name for name in state["groups"] if name not in known or name in groups]
    if doc.status == "Open" and method != "after_delete":
        for group in groups:
            if group not in state["groups"]:
                state["groups"].append(group)
                state["is_new"] = 0
    if pair:
        frappe.db.set_value(JOURNAL, pair.name, "assignment_state", encode(state), update_modified=False)
    else:
        frappe.db.set_value(INTAKE, entry.name, "archive", encode(proof), update_modified=False)


def restore(issue, pair):
    if not pair.assignment_state:
        return
    state = frappe.parse_json(pair.assignment_state)
    original = initial(issue)
    if all(state[key] == original[key] for key in ("groups", "is_new")):
        return
    for row in list(issue.custom_z_user_group or []):
        if row.user_group not in state["groups"]:
            issue.remove(row)
    retained = {row.user_group for row in issue.custom_z_user_group or []}
    for group in state["groups"]:
        if group not in retained:
            issue.append("custom_z_user_group", {"user_group": group})
    issue.update_child_table("custom_z_user_group")
    frappe.db.set_value("Issue", issue.name, "custom_is_new", state["is_new"], update_modified=False)
