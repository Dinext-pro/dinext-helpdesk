"""Operator preflight and comparison of Issue source snapshots."""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import frappe

from .mapping import VALUES, project_values
from . import mail_history
from .runner import JOURNAL, digest, operator, snapshot


def source_fingerprints(project=None):
    operator()
    filters = {"project": project} if project else {}
    pairs = {row.source_id: row for row in frappe.get_all(
        JOURNAL, filters={"source_id": ["is", "set"]}, fields=["source_id", "ticket_id", "assignment_state"]
    )}
    return {
        name: digest(snapshot(frappe.get_doc("Issue", name), pairs.get(name)))
        for name in frappe.get_all("Issue", filters=filters, pluck="name", order_by="name")
    }


def source_manifest_path(manifest_id):
    from .runs import validate

    validate(manifest_id)
    return Path(frappe.get_site_path("private", f"issue-source-{manifest_id}.json"))


def export_source_manifest(manifest_id, project=None):
    """Save the full source fingerprints in an operator-only file."""
    operator()
    path = source_manifest_path(manifest_id)
    fingerprints = source_fingerprints(project)
    baseline = dict(site=frappe.local.site, project=project, issues=fingerprints)
    fingerprint = digest(baseline)
    with NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent) as target:
        json.dump(dict(baseline=baseline, fingerprint=fingerprint), target, ensure_ascii=False, sort_keys=True)
        target.flush()
        os.fsync(target.fileno())
        os.link(target.name, path)
    return dict(total=len(fingerprints), fingerprint=fingerprint)


def source_delta(manifest_id):
    """Compare an operator snapshot with the current, frozen migration source."""
    from .runs import lock_site

    operator()
    if frappe.conf.get("dinext_issue_writer") != "freeze":
        raise frappe.ValidationError("Freeze Issue and Helpdesk writes before comparing source snapshots")
    lock_site()
    try:
        saved = json.loads(source_manifest_path(manifest_id).read_text(encoding="utf8"))
    except (FileNotFoundError, UnicodeError, json.JSONDecodeError) as exc:
        raise frappe.ValidationError("Cannot read the Issue source manifest") from exc
    if not isinstance(saved, dict) or not isinstance(saved.get("baseline"), dict):
        raise frappe.ValidationError("Invalid Issue source manifest")
    baseline = saved["baseline"]
    previous = baseline.get("issues")
    if (baseline.get("site") != frappe.local.site or not isinstance(previous, dict)
            or saved.get("fingerprint") != digest(baseline)):
        raise frappe.ValidationError("Invalid Issue source manifest")
    current = source_fingerprints(baseline.get("project"))
    return dict(
        added=sorted(current.keys() - previous.keys()),
        removed=sorted(previous.keys() - current.keys()),
        changed=sorted(key for key in current.keys() & previous.keys() if current[key] != previous[key]),
        total=len(current),
        fingerprint=digest(dict(site=frappe.local.site, project=baseline.get("project"), issues=current)),
    )


def build_manifest(project=None):
    operator()
    unknown, missing = defaultdict(Counter), defaultdict(Counter)
    options = {
        field: set(frappe.get_all(dt, pluck="name"))
        for field, dt in (("status", "HD Ticket Status"), ("priority", "HD Ticket Priority"),
                          ("ticket_type", "HD Ticket Type"))
    }
    keys = {}
    parents = {}
    target = {}
    statuses = Counter()
    from .internal import FIELDS, historical
    services = Counter()
    filters = {"project": project} if project else {}
    for name in frappe.get_all("Issue", filters=filters, pluck="name", order_by="name"):
        issue = frappe.get_doc("Issue", name)
        keys[name] = digest(issue.as_dict())
        parents[name] = issue.issue_split_from
        statuses[issue.status or ""] += 1
        mapped, errors = project_values({k: issue.get(k) for k in ("status", "issue_type", "priority")})
        if "issue_type" in errors and historical(issue):
            errors.pop("issue_type")
            services["total"] += 1
            for f in FIELDS:
                if not issue.get(f):
                    services["empty_" + f] += 1
        for field, value in errors.items():
            unknown[field][value if value is not None else "<null>"] += 1
        for row in issue.get("identification") or []:
            if row.type not in VALUES["identification_type"][1]:
                unknown["identification_type"][row.type or ""] += 1
        for field, value in mapped.items():
            if value not in options[field]:
                missing[field][value] += 1
    for row in frappe.get_all("HD Ticket", fields=["*"]):
        target[str(row.name)] = digest(row)
    deliveries = mail_history.inventory(list(keys))
    from .split_graph import report
    return dict(issues=len(keys), tickets=len(target), statuses=dict(statuses), split=report(parents),
                mail_queue=len(deliveries), unsettled=sum(not r["delivered"] for r in deliveries.values()),
                mail_fingerprint=digest(deliveries),
                fingerprint=digest(keys), target_fingerprint=digest(target),
                internal=dict(services), unknown=dict(unknown), missing=dict(missing))


def summary():
    report = build_manifest()
    for field in ("unknown", "missing"):
        report[field] = {k: sum(v.values()) for k, v in report[field].items()}
    return report


def channel_baseline(native):
    """Hash conversations in either direction without exposing handles or messages."""
    operator()
    kind = "Channel Conversation"
    field = frappe.get_meta("HD Ticket").get_field("huf_channel_conversation")
    if not frappe.db.exists("DocType", kind):
        if field or any(native.values()):
            raise frappe.ValidationError("Missing Channel Conversation on the target site")
        return None
    if field and (field.fieldtype != "Link" or field.options != kind):
        raise frappe.ValidationError("Unexpected Helpdesk conversation link")
    direct = {value for value in native.values() if value}
    rows = {}
    if native:
        filters = [["handoff_doctype", "=", "HD Ticket"], ["handoff_name", "in", list(native)]]
        for row in frappe.get_all(kind, filters=filters, fields=["*"]):
            rows[row.name] = row
    extra = direct - rows.keys()
    if extra:
        for row in frappe.get_all(kind, filters={"name": ["in", list(extra)]}, fields=["*"]):
            rows[row.name] = row
    evidence = {key: [row] for key, row in rows.items()}
    if rows:
        for dt, link, filters in (
            ("DocShare", "share_name", {"share_doctype": kind}),
            ("Version", "docname", {"ref_doctype": kind}),
            ("Gateway Event", "channel_conversation", {}),
        ):
            if not frappe.db.exists("DocType", dt) or not frappe.get_meta(dt).has_field(link):
                continue
            filters[link] = ["in", list(rows)]
            for item in frappe.get_all(dt, filters=filters, fields=["*"], order_by="name asc"):
                evidence[item[link]].append([dt, digest(item)])
    acl = {dt: digest(frappe.get_all(dt, filters={key: kind}, fields=["*"], order_by="name asc"))
           for dt, key in (("DocPerm", "parent"), ("Custom DocPerm", "parent"), ("User Permission", "allow"))}
    return dict(conversations={digest(key): digest(items) for key, items in evidence.items()},
                missing=sorted(digest(key) for key in direct - rows.keys()),
                acl=acl, field=digest(field.as_dict()) if field else None)


def native_baseline():
    """Operator-only D20 comparison. Run after dictionary preparation and under a write freeze."""
    from .links import indirect_files, references
    from .runner import JOURNAL, TICKET

    operator()
    paired = set(frappe.get_all(JOURNAL, pluck="ticket_id")) if frappe.db.exists("DocType", JOURNAL) else set()
    from .intake import INTAKE
    if frappe.db.exists("DocType", INTAKE):
        paired.update(frappe.get_all(INTAKE, filters={"issue": ["is", "not set"]}, pluck="ticket_id"))
    tickets = {}
    channels = {}
    for key in frappe.get_all(TICKET, pluck="name"):
        if str(key) in paired:
            continue
        doc = frappe.get_doc(TICKET, key)
        channels[str(key)] = doc.get("huf_channel_conversation")
        links = references(TICKET, key)
        versions = frappe.get_all("Version", filters={"ref_doctype": TICKET, "docname": str(key)},
                                  fields=["*"], order_by="name asc")
        tickets[digest(str(key))] = digest([doc.as_dict(), links, indirect_files(doc, links), versions,
                                           mail_history.collect(None, links, str(key))])
    settings = {}
    for kind in ("HD Settings", "ERPNext HD Settings", "HD Team", "HD Service Level Agreement",
                 "HD Ticket Template", "HD Ticket Status", "HD Ticket Priority", "HD Ticket Type",
                 "Assignment Rule", "Custom DocPerm", "DocPerm", "User Permission"):
        if not frappe.db.exists("DocType", kind):
            settings[kind] = None
            continue
        if frappe.get_meta(kind).issingle:
            settings[kind] = digest(frappe.get_doc(kind).as_dict())
            continue
        filters = {}
        if kind in ("Custom DocPerm", "DocPerm"):
            filters = {"parent": TICKET}
        elif kind == "Assignment Rule":
            filters = {"document_type": TICKET}
        elif kind == "User Permission":
            filters = {"allow": TICKET}
        keys = frappe.get_all(kind, filters=filters, pluck="name")
        settings[kind] = digest({key: frappe.get_doc(kind, key).as_dict() for key in keys})
    return {"tickets": tickets, "settings": settings, "channels": channel_baseline(channels)}
