"""Move existing references without duplicating messages, files or notifications."""
from hashlib import sha256

import frappe


PAIRS = {
    "Communication": ("reference_doctype", "reference_name"),
    "Communication Link": ("link_doctype", "link_name"),
    "Comment": ("reference_doctype", "reference_name"),
    "File": ("attached_to_doctype", "attached_to_name"),
    "ToDo": ("reference_type", "reference_name"),
    "DocShare": ("share_doctype", "share_name"),
    "Tag Link": ("document_type", "document_name"),
    "Document Follow": ("ref_doctype", "ref_docname"),
    "Notification Log": ("document_type", "document_name"),
}


def file_hash(row):
    file = frappe.get_doc("File", row.name)
    if file.is_remote_file:
        raise frappe.ValidationError("Remote file needs explicit reconciliation")
    try:
        content = file.get_content()
    except FileNotFoundError:
        raise frappe.ValidationError("An attachment is missing from site storage") from None
    if isinstance(content, str):
        content = content.encode()
    row["bytes_sha256"] = sha256(content).hexdigest()


def indirect_files(issue, links):
    """Keep secondary parents intact, including mail CID references and child row IDs."""
    parents = {}
    for child in issue.get_all_children():
        parents.setdefault(child.doctype, set()).add(child.name)
    for item in links:
        kind, row = item["doctype"], item["row"]
        if kind in ("Communication", "Comment"):
            parents.setdefault(kind, set()).add(row["name"])
        elif kind == "Communication Link" and row.get("parenttype") == "Communication":
            parents.setdefault("Communication", set()).add(row["parent"])
    result = {}
    for kind, names in parents.items():
        for row in frappe.get_all("File", filters={"attached_to_doctype": kind,
                                  "attached_to_name": ["in", list(names)]}, fields=["*"]):
            file_hash(row)
            result[row.name] = row
    return result


def references(dt, key):
    records = []
    for kind, (type_field, id_field) in PAIRS.items():
        if not frappe.db.exists("DocType", kind):
            continue
        for row in frappe.get_all(kind, filters={type_field: dt, id_field: key},
                                  fields=["*"], order_by="name asc"):
            if kind == "File":
                file_hash(row)
            records.append({"doctype": kind, "row": row})
    return records


def move(records, before, source, after, target):
    for item in records:
        kind, row = item["doctype"], item["row"]
        t, k = PAIRS[kind]
        current = frappe.db.get_value(kind, row["name"], [t, k], for_update=True)
        if current and tuple(current) == (after, target):
            continue
        if not current or tuple(current) != (before, source):
            raise frappe.ValidationError("Reference changed during migration")
        frappe.db.set_value(kind, row["name"], {t: after, k: target}, update_modified=False)


def refresh_indexes(doctype, name, records):
    """Rebuild Desk caches from the moved rows without assignment events or notifications."""
    todos = [item["row"] for item in records if item["doctype"] == "ToDo"]
    if todos:
        frappe.get_doc("ToDo", todos[0]["name"]).update_in_reference()
        actual = frappe.db.get_value(doctype, name, "_assign")
        expected = [row["allocated_to"] for row in todos
                    if row.get("allocated_to") and row.get("status") not in ("Cancelled", "Closed")]
        if sorted(frappe.parse_json(actual) if actual else []) != sorted(expected):
            raise frappe.ValidationError("Assignment cache mismatch")
    tags = sorted({item["row"]["tag"] for item in records
                   if item["doctype"] == "Tag Link" and item["row"].get("tag")})
    if tags:
        frappe.db.set_value(doctype, name, "_user_tags", "," + ",".join(tags), update_modified=False)


def liked_users(doc):
    try:
        users = frappe.parse_json(doc.get("_liked_by") or "[]")
    except ValueError as exc:
        raise frappe.ValidationError("Malformed favourites") from exc
    if (not isinstance(users, list) or not all(isinstance(u, str) and u.strip() for u in users)
            or len(set(users)) != len(users)):
        raise frappe.ValidationError("Invalid favourites")
    return set(users)


def removed_likes(issue, ticket, records):
    """Frappe removes the author's Like comment when they undo a favourite."""
    removed = liked_users(issue) - liked_users(ticket)
    return {("Comment", item["row"]["name"]) for item in records
            if item["doctype"] == "Comment" and item["row"].get("comment_type") == "Like"
            and item["row"].get("owner") in removed}


def tag_names(value):
    return set(filter(None, (value or "").split(",")))


def removed_tag_links(ticket, records, initial):
    """Accept a removed tag only when the index and the physical link changed."""
    removed = tag_names(initial.get("_user_tags")) - tag_names(ticket.get("_user_tags"))
    if not removed:
        return set()
    return {("Tag Link", item["row"]["name"]) for item in records
            if item["doctype"] == "Tag Link" and item["row"]["tag"] in removed
            and not frappe.db.exists("Tag Link", item["row"]["name"])}


def checked_indexes(ticket, records, initial):
    """Accept derived fields only when the complete backing rows agree."""
    changes = {k: ticket.get(k) for k, v in initial.items() if ticket.get(k) != v}
    if "_assign" in changes:
        expected = [x["row"]["allocated_to"] for x in records if x["doctype"] == "ToDo"
                    and x["row"].get("allocated_to") and x["row"]["status"] not in ("Cancelled", "Closed")]
        if sorted(frappe.parse_json(changes["_assign"] or "[]")) != sorted(expected):
            raise frappe.ValidationError("Inconsistent assignments")
    if "_user_tags" in changes:
        expected = {x["row"]["tag"] for x in records if x["doctype"] == "Tag Link"}
        if tag_names(changes["_user_tags"]) != expected:
            raise frappe.ValidationError("Inconsistent tags")
    return changes
