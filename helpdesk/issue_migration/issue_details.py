"""Editable Issue child rows projected onto an active Helpdesk ticket."""
import frappe
from frappe.model.naming import set_new_name

from .access import source_access
from .mapping import shipped
from .runner import JOURNAL, digest, encode

FIELDS = {
    "identification": ("type", "code"),
    "participants": ("role", "type", "participant"),
}
PARTICIPANT_TYPES = ("User", "Contact")


def permitted(issue, table, action):
    field = issue.meta.get_field(table)
    if not field:
        return False
    child = frappe.get_meta(field.options)
    levels = issue.get_permlevel_access(action)
    return all(df and (not df.permlevel or df.permlevel in levels)
               and (action == "read" or not df.read_only)
               for df in (field, *(child.get_field(key) for key in FIELDS[table])))


def visible(table, row):
    if table == "identification":
        return True
    return bool(row.type and row.participant and frappe.db.exists("DocType", row.type)
                and frappe.db.exists(row.type, row.participant)
                and frappe.has_permission(row.type, "read", doc=row.participant))


def overlay(issue, state):
    for table, changes in state.get("detail_edits", {}).items():
        if table not in FIELDS:
            raise frappe.ValidationError("Invalid Issue child table")
        original = {str(row.name): row for row in issue.get(table) or []}
        for change in changes:
            name, values = str(change["name"]), change["values"]
            if values is None:
                issue.remove(original[name])
            elif name in original:
                original[name].update(values)
            else:
                issue.append(table, dict(values, name=name, __islocal=1))
        for idx, row in enumerate(issue.get(table) or [], 1):
            row.idx = idx


def restore(issue, state):
    overlay(issue, state)
    for table in state.get("detail_edits", {}):
        issue.update_child_table(table)


def roles(issue):
    child = frappe.get_meta(issue.meta.get_field("participants").options)
    return child.get_field("role").options.splitlines()


def describe(data, issue, ticket, state):
    from helpdesk.utils import is_agent

    can_write = is_agent() and ticket.has_permission("write") and source_access(
        issue.name, ticket.name, frappe.session.user, "write")
    for table, fields in FIELDS.items():
        if not permitted(issue, table, "read"):
            continue
        data[table] = [dict(name=str(row.name), **{key: row.get(key) for key in fields})
                       for row in issue.get(table) or [] if visible(table, row)]
        if can_write and permitted(issue, table, "write"):
            data.setdefault("detail_versions", {})[table] = digest(
                [issue.name, table, data[table], state.get("detail_edits", {}).get(table)])
    versions = data.get("detail_versions", {})
    if "identification" in versions:
        data["identification_types"] = [
            value for value in shipped("identification_type")
            if frappe.db.exists("Issue Identification Type", value)
            and frappe.has_permission("Issue Identification Type", "select", doc=value)
        ]
    if "participants" in versions:
        data["participant_roles"] = roles(issue)
        data["participant_types"] = [
            kind for kind in PARTICIPANT_TYPES if frappe.has_permission(kind, "read")
        ]


@frappe.whitelist(methods=["POST"])
def change(ticket: str, table: str, version: str, values: str):
    from helpdesk.utils import is_agent
    from .project import context

    if table not in FIELDS or not is_agent():
        raise frappe.PermissionError
    doc = frappe.get_doc("HD Ticket", ticket, for_update=True)
    doc.check_permission("read")
    doc.check_permission("write")
    pair = frappe.db.get_value(JOURNAL, {"ticket_id": str(doc.name), "active": 1},
                               ["name", "source_id", "assignment_state"], as_dict=True, for_update=True)
    if not pair:
        raise frappe.PermissionError
    current = context(doc)
    expected = (current or {}).get("detail_versions", {}).get(table)
    if not expected:
        raise frappe.PermissionError
    if version != expected:
        frappe.throw(frappe._("Reload the ticket before changing its details"))
    values = frappe.parse_json(values)
    if not isinstance(values, dict):
        frappe.throw(frappe._("Invalid row"))
    name = values.pop("name", None)
    prior = next((row for row in current[table] if row["name"] == name), None)
    if name is not None and not prior:
        raise frappe.PermissionError
    issue = frappe.get_doc("Issue", pair.source_id)
    state = frappe.parse_json(pair.assignment_state or "{}")
    changes = state.setdefault("detail_edits", {}).setdefault(table, [])
    existing = next((row for row in changes if row["name"] == name), None)
    if prior and set(values) == {"remove"} and values["remove"] is True:
        if existing and "creation" in existing["values"]:
            changes.remove(existing)
        elif existing:
            existing["values"] = None
        else:
            changes.append(dict(name=name, values=None))
    else:
        child = frappe.get_meta(issue.meta.get_field(table).options)
        if set(values) != set(FIELDS[table]) or any(
                not isinstance(value, str) or not value.strip()
                or len(value) > (child.get_field(key).length or 140)
                for key, value in values.items()):
            frappe.throw(frappe._("Invalid row fields"))
        kind = values["type"]
        if table == "identification":
            if kind not in current["identification_types"] and (not prior or kind != prior["type"]):
                raise frappe.PermissionError
        elif (kind not in PARTICIPANT_TYPES or values["role"] not in current["participant_roles"]
              or not frappe.db.exists(kind, values["participant"])
              or not frappe.has_permission(kind, "read", doc=values["participant"])):
            raise frappe.PermissionError
        now = frappe.utils.now()
        values.update(modified=now, modified_by=frappe.session.user)
        if not prior:
            row = issue.append(table, values)
            set_new_name(row)
            name = str(row.name)
            values.update(creation=now, owner=frappe.session.user)
        elif existing and "creation" in existing["values"]:
            values.update(creation=existing["values"]["creation"], owner=existing["values"]["owner"])
        if existing:
            existing["values"] = values
        else:
            changes.append(dict(name=name, values=values))
    if not changes:
        del state["detail_edits"][table]
    frappe.db.set_value(JOURNAL, pair.name, "assignment_state", encode(state), update_modified=False)
    return context(doc)
