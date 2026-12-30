"""Move a registered ticket's timeline once, retaining verifiable rollback boundaries."""
import frappe
from frappe.utils import get_datetime, now_datetime

from . import mail_history
from .intake import INTAKE
from .links import indirect_files, move, references
from .mapping import restore_values
from .runner import JOURNAL, TICKET, digest, encode


def lineage(ticket):
    ids = {ticket}
    while True:
        state = frappe.db.get_value(INTAKE, {"ticket_id": ticket, "channel": "Split",
                                   "issue": ["is", "not set"]}, "archive")
        if not state:
            return ids
        parent = frappe.parse_json(state)["split"]["parent"]
        if parent in ids or str(frappe.db.get_value(TICKET, ticket, "ticket_split_from")) != parent:
            raise frappe.PermissionError
        ids.add(parent)
        ticket = parent


def selected(records, anchor):
    def stamp(row):
        return get_datetime(row.get("communication_date") or row["creation"])

    def order(row):
        return (stamp(row), get_datetime(row["creation"]), row["name"])

    messages = {x["row"]["name"]: x["row"] for x in records if x["doctype"] == "Communication"}
    if anchor not in messages or messages[anchor].communication_type != "Communication":
        raise frappe.PermissionError
    cutoff = order(messages[anchor])
    if not any(row.communication_type == "Communication" and order(row) < cutoff for row in messages.values()):
        frappe.throw(frappe._("Keep the first email in the original ticket"))
    result = []
    for item in records:
        kind, row = item["doctype"], item["row"]
        if kind == "Communication Link":
            if row.parenttype != "Communication":
                continue
            mail = messages.get(row.parent) or frappe.db.get_value(
                "Communication", row.parent, ["name", "creation", "communication_date"], as_dict=True)
            if not mail:
                frappe.throw(frappe._("Missing linked communication"))
            if order(mail) >= cutoff:
                result.append(item)
        elif kind == "Communication" and order(row) >= cutoff:
            result.append(item)
        elif kind in ("Comment", "File") and stamp(row) >= cutoff[0]:
            result.append(item)
    notes = {x["row"]["name"] for x in result if x["doctype"] == "Comment"}
    for item in records:
        if item["doctype"] == "Comment":
            row = item["row"]
            parent = row.get("custom_reply_to")
            if parent and (parent in notes) != (row.name in notes):
                frappe.throw(frappe._("Select a split point that keeps the comment thread together"))
    return result


def signatures(records, files):
    # Delivery state can advance, but never accept an altered message or file.
    result = {}
    fields = {"Communication": ("sender", "recipients", "cc", "bcc", "content", "message_id"),
              "Comment": ("content", "owner", "custom_reply_to", "custom_visibility"),
              "File": ("file_url", "is_private", "bytes_sha256"),
              "Communication Link": ("parent", "parenttype")}
    for item in records:
        kind, row = item["doctype"], item["row"]
        if kind in fields:
            result[kind + "/" + row["name"]] = digest([row.get(k) for k in fields[kind]])
    for name, row in files.items():
        result["attachment/" + name] = digest(row)
    return result


def perform(ticket_id, subject, communication_id):
    """Called after Helpdesk checks agent and write rights. None delegates ordinary HD tickets."""
    from .access import require_guards
    from .lifecycle import tracked

    ticket_id = str(ticket_id)
    if not tracked(ticket_id):
        return
    require_guards()
    frappe.db.savepoint("registered_ticket_split")
    try:
        return _perform(ticket_id, subject, communication_id)
    except Exception:
        frappe.db.rollback(save_point="registered_ticket_split")
        raise


def _perform(ticket_id, subject, communication_id):
    if frappe.conf.get("dinext_issue_writer") in ("freeze", "issue"):
        frappe.throw(frappe._("Splitting is suspended during the handover"))
    if not subject.strip() or len(subject) > 140:
        raise frappe.ValidationError
    subject = subject.strip()
    pair = frappe.db.get_value(JOURNAL, {"ticket_id": ticket_id}, ["name", "source_id", "active",
                               "assignment_state"], as_dict=True, for_update=True)
    if pair:
        if not pair.active:
            raise frappe.PermissionError
        project, customer = frappe.db.get_value("Issue", pair.source_id, ["project", "customer"])
        storage = JOURNAL, pair.name, "assignment_state"
        state = frappe.parse_json(pair.assignment_state or "{}")
        root, route = ticket_id, None
    else:
        entry = frappe.get_doc(INTAKE, ticket_id, for_update=True)
        if entry.issue:
            raise frappe.PermissionError
        project, customer = entry.project, entry.customer
        storage = INTAKE, entry.name, "archive"
        state = frappe.parse_json(entry.archive or "{}")
        previous = state.get("split", {})
        root, route = previous.get("root", ticket_id), previous.get("route", entry.channel)
        if previous.get("anchor") == communication_id:
            if previous["subject"] != subject:
                frappe.throw(frappe._("This message already starts a split ticket"))
            return ticket_id
    parent = frappe.get_doc(TICKET, ticket_id, for_update=True)
    parent.check_permission("write")
    if parent.is_merged or parent.status == "Closed" or not frappe.has_permission(TICKET, "create"):
        raise frappe.PermissionError
    from .internal import stored
    info = stored(ticket_id)
    try:
        restore_values({"priority": parent.priority} if info and not parent.ticket_type else
                       {"priority": parent.priority, "ticket_type": parent.ticket_type})
    except KeyError:
        frappe.throw(frappe._("The split ticket needs a shipped priority and type"))
    records = references(TICKET, ticket_id)
    portion = selected(records, communication_id)
    mail_history.require_drained({"mail_queue": mail_history.collect(None, portion, ticket_id)})
    now = now_datetime()
    child = frappe.new_doc(TICKET)
    attached = indirect_files(child, portion)
    child.update({k: parent.get(k) for k in ("owner", "raised_by", "contact", "customer", "email_account",
                                            "via_customer_portal", "priority", "ticket_type", "agent_group")})
    child.update(dict(subject=subject, status="Open", status_category="Open", ticket_split_from=ticket_id,
                      opening_date=now.date(), opening_time=now.time()))
    child.generate_key()
    # HD after_insert would duplicate the first communication and send an acknowledgement.
    child.db_insert()
    name = str(child.name)
    child.reload()
    proof = dict(root=root, route=route, parent=ticket_id, anchor=communication_id, subject=subject,
                 created=str(child.creation), owner=child.owner, user=frappe.session.user,
                 rows=signatures(portion, attached))
    if info:
        proof["internal"] = info
    frappe.get_doc(doctype=INTAKE, name=name, ticket_id=name, channel="Split", project=project,
                   customer=customer, message_key=digest(["split", communication_id]),
                   archive=encode({"split": proof})).db_insert()
    child.check_permission("read")
    move(portion, TICKET, ticket_id, TICKET, name)
    state.setdefault("splits", {})[name] = digest(proof)
    frappe.db.set_value(*storage, encode(state), update_modified=False)
    from .intake import sync_virtual_task
    sync_virtual_task(child, project)
    for item in portion:
        frappe.clear_document_cache(item["doctype"], item["row"]["name"])
    parent.publish_update()
    return name


def inspect_children(ticket, state, seen=None):
    """Verify every descendant before restoring anything. Include descendants in parent evidence."""
    children = state.get("splits", {})
    if not children:
        return []
    if frappe.conf.get("dinext_issue_writer") != "freeze":
        frappe.throw("Freeze intake before reversing a split")
    if seen is None:
        seen = {str(ticket.name)}
    plans = []
    for name, checksum in sorted(children.items()):
        if name in seen:
            frappe.throw("Cyclic split history")
        seen.add(name)
        entry = frappe.get_doc(INTAKE, name, for_update=True)
        child = frappe.get_doc(TICKET, name, for_update=True)
        child_state = frappe.parse_json(entry.archive)
        proof = child_state.get("split")
        if (entry.channel != "Split" or entry.issue or not proof or digest(proof) != checksum
                or proof["parent"] != str(ticket.name) or str(child.ticket_split_from) != str(ticket.name)
                or proof["owner"] != child.owner or proof["created"] != str(child.creation)):
            frappe.throw("Invalid split history")
        nested = inspect_children(child, child_state, seen)
        links = references(TICKET, name)
        files = indirect_files(child, links)
        combined = evidence({"links": links, "indirect_files": files}, nested)
        actual = signatures(combined["links"], combined["indirect_files"])
        if any(actual.get(k) != v for k, v in proof["rows"].items()):
            frappe.throw("Missing or altered split history")
        plans.append(dict(name=name, children=nested, links=combined["links"], files=combined["indirect_files"]))
    return plans


def evidence(snapshot, plans):
    if not plans:
        return snapshot
    links = list(snapshot["links"])
    files = dict(snapshot.get("indirect_files", {}))
    for plan in plans:
        links.extend(plan["links"])
        files.update(plan["files"])
    return dict(snapshot, links=links, indirect_files=files)


def restore_children(plans, issue):
    from .intake import _return_ticket
    for plan in plans:
        _return_ticket(plan["name"], parent_issue=issue, plans=plan["children"])
