"""Limit imported tickets to the intersection of Helpdesk and legacy readers."""
import frappe

from .runner import JOURNAL, TICKET


def original_shares(records):
    return {item["row"]["name"]: {field: item["row"].get(field)
                                  for field in ("user", "everyone", "read", "write", "share", "submit")}
            for item in records if item["doctype"] == "DocShare"}


def validate_share_delta(previous, current):
    """Preserve revocations. Never silently promote a new HD grant to an ERP grant."""
    before, after = original_shares(previous), original_shares(current)
    for name, row in after.items():
        original = before.get(name)
        if not original or any(original[key] != row[key] for key in ("user", "everyone")):
            raise frappe.ValidationError("Review new sharing recipients before rollback")
        if any(row[key] and not original[key] for key in ("read", "write", "share", "submit")):
            raise frappe.ValidationError("Review expanded sharing rights before rollback")
    for name in before.keys() - after.keys():
        if frappe.db.get_value("DocShare", name, "name", for_update=True):
            raise frappe.ValidationError("A historical share was moved to a different document")


def shared_tickets(user, right="read", ticket=None):
    """Require the same grant, recipient and right on both sides of the cutover."""
    if user == "Guest" or right not in ("read", "write", "share") or not frappe.db.exists("DocType", JOURNAL):
        return set()
    filters = {"share_doctype": TICKET, "read": 1, right: 1}
    if ticket:
        filters["share_name"] = str(ticket)
    rows = frappe.get_all("DocShare", filters=filters, or_filters={"user": user, "everyone": 1},
                          fields=["name", "share_name", "user", "everyone"])
    if not rows:
        return set()
    pairs = frappe.get_all(JOURNAL, filters={"active": 1, "ticket_id": ["in", list({r.share_name for r in rows})]},
                           fields=["ticket_id", "assignment_state"])
    grants = {pair.ticket_id: frappe.parse_json(pair.assignment_state).get("shares", {})
              for pair in pairs if pair.assignment_state}
    allowed = set()
    for row in rows:
        old = grants.get(row.share_name, {}).get(row.name)
        if (old and old.get("read") and old.get(right) and old["user"] == row.user
                and bool(old["everyone"]) == bool(row.everyone)):
            allowed.add(row.share_name)
    return allowed


def source_access(key, ticket, user, right="read"):
    right = "read" if right in ("select", "print", "email") else right
    return bool(frappe.has_permission("Issue", right, doc=key, user=user)
                or str(ticket) in shared_tickets(user, right, ticket))


def file_visible(doc, user, ptype="read", **_context):
    """File ownership, explicit shares and aliases must not bypass a transferred parent."""
    if user == "Administrator" or not doc.is_private or not has_transfers():
        return True
    parents = {(doc.attached_to_doctype, doc.attached_to_name)}
    if doc.file_url:
        parents.update((row.attached_to_doctype, row.attached_to_name)
                       for row in frappe.get_all("File", filters={"file_url": doc.file_url, "is_private": 1},
                                                 fields=["attached_to_doctype", "attached_to_name"]))
    for kind, name in parents:
        if not name or kind not in (TICKET, "Comment", "Communication"):
            continue
        ticket = name
        if kind != TICKET:
            parent = frappe.db.get_value(kind, name, ["reference_doctype", "reference_name"], as_dict=True)
            if not parent or parent.reference_doctype != TICKET:
                continue
            ticket = parent.reference_name
        if not frappe.db.exists(JOURNAL, {"ticket_id": str(ticket)}) and not split_root(ticket):
            continue
        if not frappe.has_permission(TICKET, "read", doc=ticket, user=user):
            return False
        if kind == "Comment":
            from helpdesk.extends.comment import can_see_ticket_comments
            if not can_see_ticket_comments(ticket, user):
                return False
            if "frappe_comment_xt" in frappe.get_installed_apps():
                from frappe_comment_xt.helpers.comment import filter_comments_by_visibility
                if not filter_comments_by_visibility([frappe.get_doc(kind, name)], user):
                    return False
        if kind == "Communication" and not frappe.has_permission(kind, "read", doc=name, user=user):
            return False
    return True


def has_transfers():
    return frappe.db.exists("DocType", JOURNAL) and (frappe.db.exists(JOURNAL, {}) or has_splits())


def has_splits():
    from .intake import INTAKE
    return frappe.db.exists("DocType", INTAKE) and frappe.db.exists(
        INTAKE, {"channel": "Split", "issue": ["is", "not set"]})


def split_root(ticket):
    from .intake import INTAKE
    if not frappe.db.exists("DocType", INTAKE):
        return
    state = frappe.db.get_value(INTAKE, {"ticket_id": str(ticket), "channel": "Split",
                                        "issue": ["is", "not set"]}, "archive")
    if state:
        return frappe.parse_json(state)["split"]["root"]


def file_parents():
    if not has_splits():
        return "`tabDinext Issue Transfer`"
    return """(SELECT ticket_id, active FROM `tabDinext Issue Transfer`
        UNION ALL SELECT ticket_id, 1 FROM `tabDinext Helpdesk Intake`
        WHERE channel='Split' AND COALESCE(issue, '')='')"""


def permitted_names(kind, user):
    if user != frappe.session.user:
        return None
    try:
        sql = frappe.get_list(kind, fields=["name"], order_by=None, limit_page_length=0, run=False, user=user)
    except frappe.PermissionError:
        return None
    return sql if isinstance(sql, str) and sql.strip() else None


def file_conditions(user=None, doctype=None):
    """Constrain File lists even for file owners and secondary links to the same URL."""
    user = user or frappe.session.user
    if user == "Administrator" or not has_transfers():
        return ""
    allowed = permitted_names(TICKET, user)
    denied = ["transfer.active = 0", f"transfer.ticket_id NOT IN ({allowed})" if allowed else "1=1"]
    from helpdesk.utils import is_agent
    if not is_agent(user):
        denied.append("note.name IS NOT NULL")
    elif frappe.get_meta("Comment").has_field("custom_visibility"):
        viewer = frappe.db.escape(user, percent=False)
        denied.append(f"""(note.owner != {viewer} AND (
            note.custom_visibility = 'Visible to only you' OR
            (note.custom_visibility = 'Visible to mentioned' AND NOT EXISTS (
                SELECT 1 FROM `tabUser Group Member` mentioned
                WHERE mentioned.parenttype = 'Comment' AND mentioned.parent = note.name
                AND mentioned.user = {viewer}
            ))
        ))""")
    messages = permitted_names("Communication", user)
    denied.append(f"(mail.name IS NOT NULL AND mail.name NOT IN ({messages}))"
                  if messages else "mail.name IS NOT NULL")
    return f"""(`tabFile`.is_private = 0 OR NOT EXISTS (
        SELECT 1 FROM `tabFile` related
        LEFT JOIN `tabComment` note ON related.attached_to_doctype = 'Comment'
            AND note.name = related.attached_to_name AND note.reference_doctype = 'HD Ticket'
        LEFT JOIN `tabCommunication` mail ON related.attached_to_doctype = 'Communication'
            AND mail.name = related.attached_to_name AND mail.reference_doctype = 'HD Ticket'
        JOIN {file_parents()} transfer ON transfer.ticket_id = CASE
            WHEN related.attached_to_doctype = 'HD Ticket' THEN related.attached_to_name
            ELSE COALESCE(note.reference_name, mail.reference_name) END
        WHERE related.file_url = `tabFile`.file_url AND related.is_private = 1
            AND ({" OR ".join(denied)})
    ))"""


def require_guards():
    from frappe import permissions
    from frappe.model.db_query import DatabaseQuery

    checks = (
        (permissions, "has_final_permission", "final_has_permission", TICKET, "visible"),
        (permissions, "has_final_permission", "final_has_permission", "File", "file_visible"),
        (DatabaseQuery, "get_final_permission_query_conditions", "final_permission_query_conditions", TICKET, "conditions"),
        (DatabaseQuery, "get_final_permission_query_conditions", "final_permission_query_conditions", "File", "file_conditions"),
    )
    for owner, method, hook, kind, handler in checks:
        handlers = frappe.get_hooks(hook, {}).get(kind, [])
        if not hasattr(owner, method) or f"{__name__}.{handler}" not in handlers:
            raise frappe.ValidationError("Install Dinext record and list access guards before import")


def portal_owner_access(user):
    """A signed-in author may read a web request without general Desk access."""
    from .portal import ROUTES, enabled
    return (user == frappe.session.user and enabled() and frappe.db.exists("Web Form", {
        "route": ["in", ROUTES], "doc_type": "Issue", "login_required": 1,
        "apply_document_permissions": 0, "published": 1, "anonymous": 0, "key_required": 0,
    }))


def ticket_access(key, ticket, user):
    return bool(source_access(key, ticket, user) or (portal_owner_access(user) and
                frappe.db.exists("Issue", {"name": key, "owner": user, "via_customer_portal": 1})))


def readable_tickets(rows):
    """Check each ticket while reusing facts that are common to this read."""
    rows = list(rows)
    if not rows or frappe.session.user == "Administrator":
        return [row for row in rows if frappe.has_permission(TICKET, "read", doc=str(row.name))]

    origins = {str(row.name): str(row.name) for row in rows}
    pairs = {}
    if frappe.db.exists("DocType", JOURNAL):
        from .intake import INTAKE
        if frappe.db.exists("DocType", INTAKE):
            splits = frappe.get_all(INTAKE, filters={
                "ticket_id": ["in", list(origins)], "channel": "Split", "issue": ["is", "not set"],
            }, fields=["ticket_id", "archive"])
            for row in splits:
                if row.archive and (root := frappe.parse_json(row.archive)["split"]["root"]):
                    origins[str(row.ticket_id)] = str(root)
        pairs = {str(row.ticket_id): row for row in frappe.get_all(
            JOURNAL, filters={"ticket_id": ["in", sorted(set(origins.values()))]},
            fields=["active", "source_id", "ticket_id", "assignment_state"],
        )}

    previous = frappe.flags.get("hd_ticket_read_scope")
    frappe.flags.hd_ticket_read_scope = frappe._dict(
        user=frappe.session.user, origins=origins, pairs=pairs, facts={},
    )
    try:
        return [row for row in rows if frappe.has_permission(TICKET, "read", doc=str(row.name))]
    finally:
        frappe.flags.hd_ticket_read_scope = previous


def ticket_read_fact(user, lookup):
    scope = frappe.flags.get("hd_ticket_read_scope")
    if not scope or scope.user != user:
        return lookup(user)
    facts = scope.facts
    if lookup not in facts:
        facts[lookup] = lookup(user)
    return facts[lookup]


def visible(doc, user, ptype="read", **_context):
    if user == "Administrator" or not doc.name:
        return True
    scope = frappe.flags.get("hd_ticket_read_scope")
    if ptype == "read" and scope and scope.user == user and str(doc.name) in scope.origins:
        origin = scope.origins[str(doc.name)]
        pair = scope.pairs.get(origin)
    else:
        if not frappe.db.exists("DocType", JOURNAL):
            return True
        origin = split_root(doc.name) or str(doc.name)
        pair = frappe.db.get_value(JOURNAL, {"ticket_id": origin},
                                   ["active", "source_id", "ticket_id", "assignment_state"], as_dict=True)
    if not pair:
        return True
    if not pair.active or not ticket_access(pair.source_id, origin, user):
        return False
    from .owner_access import bridge
    try:
        bridge(pair)
    except frappe.ValidationError:
        return False
    # Only the native on_communication_update save during a customer's reply.
    scope = frappe.flags.get("hd_contact_reply")
    if (ptype == "write" and scope and scope[:2] == (str(doc.name), user)
            and doc.owner == user and doc.flags.get("ignore_customer_edit_guard")):
        if frappe.flags.get("dinext_portal_revision") == scope[:2]:
            return True
        if not source_access(pair.source_id, doc.name, user, "write"):
            from .portal_edit import can_reply
            return can_reply(pair.source_id, doc, user, scope[2])
    if ptype in ("write", "share", "delete", "export", "submit", "cancel", "amend"):
        return source_access(pair.source_id, origin, user, ptype)
    return True


def conditions(user=None, doctype=None):
    user = user or frappe.session.user
    base = _ticket_conditions(user)
    scope = frappe.flags.get("dinext_portal_list")
    if not scope:
        return base
    route, text = scope
    channel = frappe.db.escape(route)
    ticket = "CAST(`tabHD Ticket`.name AS CHAR)"
    transferred = f"SELECT 1 FROM `tabDinext Issue Transfer` tr WHERE tr.active=1 AND tr.ticket_id={ticket}"
    enrolled = f"""SELECT 1 FROM `tabDinext Helpdesk Intake` reg WHERE reg.ticket_id={ticket}
        AND COALESCE(reg.issue,'')='' AND (reg.channel IN ({channel}, 'Email') OR
          (reg.channel='Split' AND COALESCE(JSON_VALUE(reg.archive,'$.split.route'), {channel})
          IN ({channel}, 'Email')) )"""
    where = [base or "1=1", f"EXISTS ({transferred}) OR EXISTS ({enrolled})"]
    if text:
        value = frappe.db.escape(text)
        where.append(f"""LOCATE({value}, `tabHD Ticket`.subject)>0 OR {ticket}={value}
                      OR EXISTS ({transferred} AND LOCATE({value}, tr.source_id)>0)""")
    return " AND ".join(f"({part})" for part in where)


def _ticket_conditions(user):
    if user == "Administrator" or not frappe.db.exists("DocType", JOURNAL):
        return ""
    # Use the same query builder as the Issue list, including DocShare and project filters.
    # A missing Issue permission may hide imported records but never native HD tickets.
    rejected = "1=1"
    if user == frappe.session.user:
        allowed = permitted_names("Issue", user)
        if allowed:
            rejected = f"pair.source_id NOT IN ({allowed})"
        if portal_owner_access(user):
            rejected += f""" AND NOT EXISTS (SELECT 1 FROM `tabIssue` original
                WHERE original.name=pair.source_id AND original.via_customer_portal=1
                AND original.owner={frappe.db.escape(user)})"""
        grants = shared_tickets(user)
        if grants:
            ids = ", ".join(frappe.db.escape(item, percent=False) for item in sorted(grants))
            rejected = f"({rejected} AND pair.ticket_id NOT IN ({ids}))"
    match = "pair.ticket_id = CAST(`tabHD Ticket`.name AS CHAR)"
    if has_splits():
        match += """ OR pair.ticket_id = (SELECT JSON_VALUE(s.archive,'$.split.root')
            FROM `tabDinext Helpdesk Intake` s WHERE s.ticket_id=CAST(`tabHD Ticket`.name AS CHAR)
            AND s.channel='Split' AND COALESCE(s.issue,'')='')"""
    return f"""NOT EXISTS (SELECT 1 FROM `tabDinext Issue Transfer` pair
        WHERE ({match}) AND (pair.active = 0 OR {rejected}))"""
