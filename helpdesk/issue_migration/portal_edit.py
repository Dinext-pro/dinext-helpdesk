"""Narrow Web Form edits of a registered customer ticket."""
import frappe
from frappe import _
from frappe.utils.html_utils import sanitize_html

from . import portal
from .intake import INTAKE
from .mapping import project_values, restore_values, shipped
from .runner import JOURNAL, TICKET, digest, encode


def can_reply(key, doc, user, attachments):
    if not portal.enabled() or not frappe.db.exists("Issue", {
        "name": key, "owner": user, "via_customer_portal": 1,
    }):
        return False
    if not all(portal.form_for(route).allow_comments for route in portal.ROUTES):
        return False
    # The reply editor uploads directly to this ticket. Never reparent files
    # from another ticket or from a historical message.
    for file in attachments:
        if not isinstance(file, dict) or not isinstance(file.get("name"), str):
            return False
        if not frappe.db.get_value("File", {
            "name": file["name"], "owner": user, "is_private": 1, "is_folder": 0,
            "attached_to_doctype": TICKET, "attached_to_name": doc.name,
        }, "name", for_update=True):
            return False
    return True


def context(name, lock=False):
    if not portal.enabled():
        raise frappe.PermissionError
    pair = frappe.db.get_value(JOURNAL, {"ticket_id": name, "active": 1},
                               ["name", "source_id", "assignment_state"], as_dict=True, for_update=lock)
    if pair:
        if not frappe.db.exists("Issue", {"name": pair.source_id, "owner": frappe.session.user,
                                          "via_customer_portal": 1}):
            raise frappe.PermissionError
        routes = portal.ROUTES  # historical Issue has no reliable route marker
        storage = JOURNAL, pair.name, "assignment_state"
    else:
        entry = frappe.db.get_value(INTAKE, {"ticket_id": name, "channel": ["in", portal.ROUTES]},
                                    ["name", "channel", "issue", "archive"], as_dict=True, for_update=lock)
        if not entry or entry.issue:
            raise frappe.PermissionError
        routes = [entry.channel]
        storage = INTAKE, entry.name, "archive"
    doc = frappe.get_doc(TICKET, name, for_update=lock)
    doc.check_permission("read")
    if doc.owner != frappe.session.user or doc.status == "Closed" or doc.feedback:
        raise frappe.PermissionError
    state = (frappe.parse_json(pair.assignment_state or "{}") if pair else portal.verify(entry, doc))
    fields = {"subject", "description", "priority", "attachment"}
    for route in routes:
        form = portal.form_for(route)
        if not form.allow_edit or (pair and not form.has_web_form_permission("Issue", pair.source_id, "write")):
            raise frappe.PermissionError
        fields.intersection_update(row.fieldname for row in form.web_form_fields
                                   if not row.hidden and not row.read_only)
    values = dict(subject=doc.subject, description=doc.description or "")
    restore_description(values, state)
    try:
        values.update(restore_values({"priority": doc.priority}))
    except KeyError:
        fields.discard("priority")
    options = {k: v for k, v in values.items() if k in fields}
    if not options:
        raise frappe.PermissionError
    options.update(previous=digest([name, doc.modified, values, len(state.get("portal_edits", []))]),
                   priorities=list(shipped("priority")), attach="attachment" in fields)
    return doc, storage, options


def describe(name):
    try:
        return context(str(name))[2]
    except (frappe.PermissionError, frappe.DoesNotExistError):
        return None


def restore_description(values, state, snapshot=None):
    if snapshot and state.get("portal_edits"):
        messages = {item["row"]["name"]: item["row"] for item in snapshot["links"]
                    if item["doctype"] == "Communication"}
        for edit in state["portal_edits"]:
            if "message" not in edit:
                continue
            row = messages.get(edit["message"])
            if not row or digest([row["sender"], row["content"]]) != edit["message_hash"]:
                raise frappe.ValidationError(frappe._("Missing or altered portal revision"))
            for name, checksum in edit["files"].items():
                file = snapshot["indirect_files"].get(name)
                if not file or file["attached_to_name"] != row["name"] or file["bytes_sha256"] != checksum:
                    raise frappe.ValidationError(frappe._("Missing or altered portal attachment"))
    for edit in reversed(state.get("portal_edits", [])):
        if "description" in edit["changes"]:
            values.update({"description": edit["changes"]["description"]})
            break


@frappe.whitelist(methods=["POST"])
def save(name: str, previous: str, changes: dict | str, attachments: list | str | None = None):
    doc, storage, options = context(name, lock=True)
    if previous != options["previous"]:
        frappe.throw(_("The ticket has changed. Reload it before editing."), frappe.TimestampMismatchError)
    changes = frappe.parse_json(changes)
    if (not isinstance(changes, dict) or not changes.keys() <= (options.keys() & {"subject", "description", "priority"})
            or not all(isinstance(v, str) for v in changes.values())):
        raise frappe.ValidationError
    files = frappe.parse_json(attachments) if attachments else []
    if not isinstance(files, list) or (files and not options["attach"]):
        raise frappe.ValidationError
    names = [f.get("name") for f in files if isinstance(f, dict)]
    if len(names) != len(files) or not all(isinstance(n, str) for n in names) or len(set(names)) != len(names):
        raise frappe.ValidationError
    if "subject" in changes:
        changes["subject"] = changes["subject"].strip()
        if not changes["subject"] or len(changes["subject"]) > 140:
            raise frappe.ValidationError
    if "description" in changes:
        if len(changes["description"]) > 30000:
            raise frappe.ValidationError
        changes["description"] = sanitize_html(changes["description"])
    changes = {k: v for k, v in changes.items() if options[k] != v}
    if not changes and not names:
        return
    if "priority" in changes:
        values, errors = project_values({"priority": changes["priority"]})
        if errors:
            raise frappe.ValidationError
        doc.priority = values["priority"]
    uploads = portal.uploads(names, frappe.session.user)
    if "subject" in changes or "priority" in changes:
        doc.subject = changes.get("subject", doc.subject)
        doc.flags.ignore_customer_edit_guard = True
        doc.flags.ignore_permlevel_for_fields = ["priority"]
        doc.save(ignore_permissions=True)
        doc.reload()
    evidence = {}
    if "description" in changes or names:
        message = _("Updated description") if "description" in changes else _("Additional attachments")
        scope = frappe.flags.get("dinext_portal_revision")
        try:
            frappe.flags.dinext_portal_revision = (name, frappe.session.user)
            doc.create_communication_via_contact("<p>" + message + "</p>" + changes.get("description", ""), uploads)
        finally:
            frappe.flags.dinext_portal_revision = scope
        from .links import file_hash
        message_id = doc.flags.last_contact_communication
        row = frappe.db.get_value("Communication", {"name": message_id, "reference_doctype": TICKET,
                                  "reference_name": name}, ["sender", "content"], as_dict=True)
        if not row:
            raise frappe.ValidationError(frappe._("Missing portal revision"))
        checksums = {}
        for filename in names:
            file = frappe.get_doc("File", filename).as_dict()
            if file.attached_to_doctype != "Communication" or file.attached_to_name != message_id:
                raise frappe.ValidationError(frappe._("Missing portal attachment"))
            file_hash(file)
            checksums[filename] = file.bytes_sha256
        evidence = dict(message=message_id, message_hash=digest([row.sender, row.content]), files=checksums)
    state = frappe.parse_json(frappe.db.get_value(*storage, for_update=True) or "{}")
    state.setdefault("portal_edits", []).append(dict(
        user=frappe.session.user, at=str(frappe.utils.now_datetime()), **evidence,
        before={k: options[k] for k in changes}, changes=changes,
    ))
    frappe.db.set_value(*storage, encode(state), update_modified=False)
