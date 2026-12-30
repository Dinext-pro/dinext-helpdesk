"""T06. Read-only discovery for the operator CLI. Keep review keys off public logs."""
import hashlib
import json
import os
from pathlib import Path
import re

REFERENCE = re.compile(rb"(?<![a-z0-9])(?:tab)?issues?(?![a-z0-9])|support-teaching|(?-i:Issue[A-Z])", re.I)
EXTENSIONS = set(".py .js .mjs .cjs .ts .jsx .tsx .vue .sql .json .html .jinja .jinja2 .yml .yaml .xml .sh".split())
SKIP = {".git", "node_modules", "dist", "__pycache__", ".venv", "venv", ".cache"}
EXCLUDED_FEATURES = {"F03", "F17", "F21", "F22", "F23", "F24"}
MIGRATION_ROUTE = re.compile(r"F(?:0[1-9]|1\d|2[0-8])|D(?:0[1-9]|1\d|20)|archive:\S+")
TABLES = (
    "DocField", "Custom Field", "Property Setter", "DocType Link", "Client Script",
    "Server Script", "Scheduled Job Type", "Email Template", "Notification", "Email Account",
    "Assignment Rule", "Workflow", "Workflow Transition", "Webhook", "Report", "Print Format",
    "Dashboard Chart", "Dashboard Chart Source", "Number Card", "Web Form", "Web Form Field",
    "Workspace Link", "Workspace Shortcut", "Workspace", "List View Settings", "User Permission",
    "Custom DocPerm", "DocPerm", "Service Level Agreement", "Auto Repeat", "Web Page",
)


def fail(error):
    raise error


def source_entries(app, root):
    for directory, folders, files in os.walk(root, onerror=fail):
        folders[:] = sorted(name for name in folders if name not in SKIP)
        for name in sorted(files):
            path = Path(directory, name)
            if path.suffix.lower() not in EXTENSIONS or path.is_symlink():
                continue
            data = path.read_bytes()
            lower = data.lower()
            if (b"issue" in lower or b"support-teaching" in lower) and REFERENCE.search(data):
                yield f"source/{app}/{path.relative_to(root).as_posix()}", hashlib.sha256(data).hexdigest()


def database_entries(tables=TABLES):
    import frappe
    from .runner import digest, operator
    operator()
    for kind in tables:
        if not frappe.db.exists("DocType", kind):
            continue
        meta = frappe.get_meta(kind)
        columns = set(frappe.db.get_table_columns(kind))
        fields = ["name"] + (["parent", "parenttype"] if meta.istable else [])
        fields.extend(df.fieldname for df in meta.fields if df.fieldname in columns
                      and df.fieldtype != "Password" and df.fieldname not in fields)
        for row in frappe.get_all(kind, fields=fields, order_by="name"):
            if any(isinstance(value, str) and REFERENCE.search(value.encode()) for value in row.values()):
                yield f"db/{kind}/{row.name}", digest(row)


def review():
    """Private review inventory. Identifiers may contain personal data."""
    import frappe
    from .runner import operator
    operator()
    found = dict(database_entries())
    for app in frappe.get_installed_apps():
        found.update(source_entries(app, Path(frappe.get_app_path(app)).resolve().parent))
    return found


def verify(found, approved):
    if not isinstance(approved, dict):
        raise ValueError("Invalid Issue review")
    unknown = found.keys() - approved.keys()
    missing = approved.keys() - found.keys()
    changed = invalid = 0
    for key in found.keys() & approved.keys():
        item = approved[key]
        if not isinstance(item, dict):
            invalid += 1
            continue
        changed += item.get("version") != found[key]
        route, owner = item.get("route"), item.get("owner")
        if not (isinstance(owner, str) and owner.strip() and isinstance(route, str)
                and ((MIGRATION_ROUTE.fullmatch(route) and route not in EXCLUDED_FEATURES)
                     or (route.startswith("excluded:") and route.removeprefix("excluded:") in EXCLUDED_FEATURES))):
            invalid += 1
    if unknown or missing or changed or invalid:
        raise ValueError(f"Issue review: unknown={len(unknown)} missing={len(missing)} "
                         f"changed={changed} invalid={invalid}")
    return len(found)


def summary():
    from collections import Counter
    return dict(Counter("/".join(key.split("/", 2)[:2]) for key in review()))


def review_path():
    import frappe
    from .runner import operator
    operator()
    return Path(frappe.get_site_path("private", "issue-review.json"))


def export_review():
    """Create a private draft once. Never overwrite a reviewed manifest."""
    path = review_path()
    found = review()
    draft = {k: dict(version=v, owner="", route="") for k, v in found.items()}
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf8") as out:
        json.dump(draft, out, ensure_ascii=False, indent=2, sort_keys=True)
    return len(found)


def check():
    with review_path().open(encoding="utf8") as src:
        approved = json.load(src)
    return verify(review(), approved)
