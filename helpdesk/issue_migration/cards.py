"""One permission-filtered set for Issue number cards, their history and drill-down."""
import frappe
from frappe.model import get_permitted_fields
from frappe.utils import add_to_date, get_datetime, now_datetime

from .intake import INTAKE
from .mapping import VALUES
from .runner import JOURNAL, TICKET
from .virtual_task import PROJECT_FIELD

GIT = {"custom_git_development_status", "custom_git_discrepancy_flags", "custom_git_artifact_count"}
FIELDS = GIT | {"owner", "customer", "status", "priority", "_assign", "_liked_by", "custom_is_overdue"}
BASE = {"name", "subject", "creation", "status"}


def enabled():
    if not frappe.db.exists("DocType", JOURNAL) or not frappe.db.exists("DocType", INTAKE):
        return False
    return bool(
        frappe.conf.get("dinext_issue_writer") == "helpdesk"
        or frappe.db.exists(JOURNAL, {"active": 1})
        or frappe.db.exists(INTAKE, {"issue": ["is", "not set"]})
    )


def conditions(card):
    if (card.type != "Document Type" or card.function != "Count" or card.document_type != "Issue"):
        raise frappe.ValidationError("Expected an Issue count card")
    result = []
    for dynamic, raw in ((False, card.filters_json), (True, card.dynamic_filters_json)):
        for item in frappe.parse_json(raw or "[]"):
            if not isinstance(item, list) or len(item) not in (4, 5) or item[0] != "Issue":
                raise frappe.ValidationError("Unsupported Issue filter")
            field, op, value = item[1:4]
            if field not in FIELDS or op not in ("=", "!=", "in", "not in", ">", "is"):
                raise frappe.ValidationError("Unsupported Issue condition")
            if dynamic:
                if (field not in ("owner", "_assign", "_liked_by") or op != "="
                        or value not in ("eval: frappe.session.user", "evail: frappe.session.user")):
                    raise frappe.ValidationError("Unsupported dynamic filter")
                value = frappe.session.user
            if (op in ("in", "not in")) != isinstance(value, list) or (op == "is" and value != "not set"):
                raise frappe.ValidationError("Unsupported Issue value")
            if field in VALUES and any(v is not None and v not in VALUES[field][1]
                                       for v in (value if isinstance(value, list) else [value])):
                raise frappe.ValidationError("Unsupported Issue dictionary key")
            result.append((field, op, value))
    return result


def matches(row, filters):
    for field, op, expected in filters:
        actual = row.get(field)
        if field in ("_assign", "_liked_by"):
            users = frappe.parse_json(actual or "[]")
            if op == "is" and not users or op == "=" and expected in users:
                continue
            return False
        if op == "=" and actual == expected or op == "!=" and actual != expected:
            continue
        if op == "in" and actual in expected or op == "not in" and actual not in expected:
            continue
        if op == ">" and actual is not None and actual > expected:
            continue
        if op == "is" and actual in (None, ""):
            continue
        return False
    return True


def readable(kind, fields, filters):
    if not frappe.has_permission(kind, "read"):
        return
    allowed = set(get_permitted_fields(kind)) | {"name", "owner", "creation", "_assign", "_liked_by"}
    if fields - allowed:
        return
    rows = (row for row in frappe.get_list(kind, fields=sorted(fields), filters=filters, limit_page_length=0,
                                         order_by="creation desc, name desc") if fields <= row.keys())
    if kind == TICKET:
        from .access import readable_tickets
        yield from readable_tickets(rows)
        return
    for row in rows:
        if frappe.has_permission(kind, "read", doc=row.name):
            yield row


def records(card, only=None):
    card.check_permission("read")
    return issue_rows(conditions(card), only=only)


def issue_rows(filters, *, only=None, with_priority=False, extra=()):
    needed = {f for f, _, _ in filters} | ({"priority"} if with_priority else set()) | set(extra)
    output, sources = [], {}

    def collect(row, kind):
        if matches(row, filters):
            item = frappe._dict(doctype=kind, name=str(row.name), subject=row.subject,
                                status=row.status, creation=row.creation)
            if with_priority:
                item.priority = row.priority
            item.update({field: row.get(field) for field in extra})
            output.append(item)

    source_filters = {"name": only} if only else {}
    intake_filters = {"issue": ["is", "not set"]}
    if project := next((value for field, op, value in filters if field == "project" and op == "="), None):
        source_filters.update(project=project, docstatus=["!=", 2])
        intake_filters["project"] = project
    originals = list(readable("Issue", BASE | needed, source_filters))
    pairs = {}
    if originals:
        pairs = {p.source_id: p for p in frappe.get_all(
            JOURNAL, filters={"active": 1, "source_id": ["in", [row.name for row in originals]]},
            fields=["source_id", "ticket_id", "overdue", "assignment_state"],
        )}
    for row in originals:
        if row.name in pairs:
            sources[str(pairs[row.name].ticket_id)] = row
        else:
            collect(row, "Issue")
    fresh = {str(entry.ticket_id): entry for entry in frappe.get_all(
        INTAKE, filters=intake_filters, fields=["ticket_id", "customer", "project"]
        + (["archive"] if needed & {"company", "issue_type", "custom_is_overdue"} else []))} if not only else {}
    direct = set()
    if project and not only and PROJECT_FIELD in get_permitted_fields(TICKET):
        direct = {str(name) for name in frappe.get_list(
            TICKET, filters={PROJECT_FIELD: project, "docstatus": ["!=", 2]},
            pluck="name", limit_page_length=0,
        )} - sources.keys() - fresh.keys()
    ids = sources.keys() | fresh.keys() | direct
    if not ids:
        return output
    fields = BASE | (needed - GIT - {"custom_is_overdue", "company", "project", "issue_type"})
    if "issue_type" in needed:
        fields.add("ticket_type")
    if "custom_is_overdue" in needed and fresh:
        if "resolution_by" in get_permitted_fields(TICKET):
            fields.add("resolution_by")
        else:
            ids = sources.keys()
            if not ids:
                return output
    for row in readable(TICKET, fields, {"name": ["in", sorted(ids)]}):
        target = str(row.name)
        if "priority" in needed:
            priorities = VALUES["priority"][1]
            row.priority = next((key for key, value in priorities.items() if value == row.priority), None)
        if target in sources:
            source = sources[target]
            pair = pairs[source.name]
            row.customer = source.get("customer")
            row.project = source.get("project")
            row.company = source.get("company")
            row.issue_type = source.get("issue_type")
            row.custom_is_overdue = pair.overdue
            if needed & GIT:
                if frappe.parse_json(pair.assignment_state or "{}").get("git_dirty"):
                    from dinext_git.services.gitlab.projector import collect_work_item_summary, summary_fields
                    source.update(summary_fields(collect_work_item_summary("Issue", source.name)))
                for key in needed & GIT:
                    row[key] = source.get(key)
        elif target in fresh:
            if needed & GIT:
                continue
            row.customer = fresh[target].customer
            row.project = fresh[target].project
            archive = frappe.parse_json(fresh[target].get("archive") or "{}")
            internal = archive.get("split", archive).get("internal") or {}
            row.company = internal.get("company")
            row.issue_type = internal.get("issue_type")
            if "custom_is_overdue" in needed:
                from .project import native_overdue
                row.custom_is_overdue = native_overdue(row, archive, now_datetime())
        else:
            row.project = project
        if "issue_type" in needed and row.get("ticket_type"):
            types = VALUES["issue_type"][1]
            default = row.ticket_type if target in direct else None
            row.issue_type = next((key for key, value in types.items() if value == row.ticket_type), default)
        collect(row, TICKET)
    return sorted(output, key=lambda r: (r.creation, r.name), reverse=True)


def result(card: str, details: bool = False):
    if frappe.session.user == "Guest" or not frappe.has_permission("Issue", "read"):
        raise frappe.PermissionError
    doc = frappe.get_doc("Number Card", card)
    rows = records(doc)
    response = {"value": len(rows)}
    if doc.show_percentage_stats:
        unit = {"Daily": "days", "Weekly": "weeks", "Monthly": "months", "Yearly": "years"}[doc.stats_time_interval]
        cutoff = add_to_date(now_datetime(), **{unit: -1})
        previous = sum(get_datetime(r.creation) < cutoff for r in rows)
        response["change"] = (len(rows) / previous - 1) * 100 if previous else None
    if details:
        add_details(response, rows)
    return response


def add_details(response, rows):
    from helpdesk.utils import is_agent
    from .rules import target_path
    from urllib.parse import quote
    agent = is_agent()
    for row in rows:
        row.url = (target_path(row.name, agent) if row.doctype == TICKET
                   else "/app/issue/" + quote(row.name, safe=""))
    response["rows"] = rows
    response["exportable"] = all(frappe.has_permission(dt, "export") for dt in {"Issue", TICKET})
