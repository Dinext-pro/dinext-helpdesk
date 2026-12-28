"""Keep site-only internal services outside the shipped Issue type map."""
import ast

import frappe

from .mapping import shipped

FIELDS = ("custom_portal_employee", "custom_portal_name", "custom_portal_department")
SCRIPT = "Реквизиты внутренних обращений"


def policy():
    """Read literal scope only. Never run the source script on a ticket."""
    script = frappe.db.get_value("Server Script", {"name": SCRIPT, "disabled": 0,
                                 "reference_doctype": "Issue", "doctype_event": "Before Validate",
                                 "script_type": "DocType Event"}, "script")
    if not script:
        return None, ()
    try:
        rule, = ast.parse(script).body
        if not isinstance(rule, ast.If) or not isinstance(rule.test, ast.BoolOp) or not isinstance(rule.test.op, ast.And):
            raise ValueError
        company, services = rule.test.values
        for node, field, op in ((company, "doc.company", ast.Eq), (services, "doc.issue_type", ast.In)):
            if (not isinstance(node, ast.Compare) or ast.unparse(node.left) != field
                    or len(node.ops) != 1 or not isinstance(node.ops[0], op)):
                raise ValueError
        name = ast.literal_eval(company.comparators[0])
        kinds = ast.literal_eval(services.comparators[0])
        if (not isinstance(name, str) or not name or not isinstance(kinds, (tuple, list))
                or not all(isinstance(s, str) and s for s in kinds)):
            raise ValueError
        return name, tuple(s for s in kinds if s not in shipped("issue_type"))
    except (ValueError, SyntaxError, TypeError):
        frappe.throw("Review internal Issue service conditions before migration")


def historical(issue):
    if not issue.get("company") or issue.get("issue_type") in shipped("issue_type"):
        return
    company, kinds = policy()
    if issue.company == company and issue.issue_type in kinds:
        if not all(frappe.get_meta("Issue").has_field(f) for f in FIELDS):
            frappe.throw("Missing internal Issue fields")
        return {k: issue.get(k) for k in ("company", "issue_type", *FIELDS)}


def employees(company, lock=False):
    employee = frappe.qb.DocType("Employee")
    query = (frappe.qb.from_(employee).select(employee.name, employee.employee_name, employee.department)
             .where((employee.user_id == frappe.session.user) & (employee.company == company)
                    & (employee.status == "Active")).limit(2))
    return (query.for_update() if lock else query).run(as_dict=True)


def available():
    company, kinds = policy()
    if not kinds or len(employees(company)) != 1:
        return []
    existing = set(frappe.get_all("Issue Type", filters={"name": ["in", kinds]}, pluck="name"))
    return [s for s in kinds if s in existing]


def applicant(service):
    company, kinds = policy()
    if service not in kinds:
        raise frappe.PermissionError
    rows = employees(company, lock=True)
    if len(rows) != 1 or not all(frappe.get_meta("Issue").has_field(f) for f in FIELDS):
        raise frappe.PermissionError
    row = rows[0]
    return dict(company=company, issue_type=service, custom_portal_employee=row.name,
                custom_portal_name=row.employee_name, custom_portal_department=row.department)


def stored(name):
    from .runner import JOURNAL
    from .intake import INTAKE

    if frappe.db.exists("DocType", JOURNAL):
        value = frappe.db.get_value(JOURNAL, {"ticket_id": str(name)}, "assignment_state")
        if value:
            return frappe.parse_json(value).get("internal")
    if frappe.db.exists("DocType", INTAKE):
        value = frappe.db.get_value(INTAKE, {"ticket_id": str(name), "issue": ["is", "not set"]}, "archive")
        if value:
            state = frappe.parse_json(value)
            return state.get("split", state).get("internal")


def protect(doc):
    if doc.is_new():
        if frappe.flags.get("dinext_internal_insert") is not doc:
            return False
        doc.raised_by = frappe.session.user
        doc.status = "Open"
        doc.ticket_type = None
    else:
        info = stored(doc.name)
        if not info:
            return False
        previous = doc.get_doc_before_save() or frappe.db.get_value(
            "HD Ticket", doc.name, ["raised_by", "owner", "status", "status_category", "ticket_type"], as_dict=True)
        doc.ticket_type = previous.ticket_type
        if info["custom_portal_employee"]:
            doc.raised_by = previous.raised_by
            if previous.owner == frappe.session.user:
                doc.status, doc.status_category = previous.status, previous.status_category
    return True


def describe(doc, source=None):
    """Called after get_one checks ticket access. Never return a link to Employee."""
    info = stored(doc.name)
    if not info:
        return
    owner = doc.owner == frappe.session.user
    employee = info["custom_portal_employee"]
    if source is not None:
        # Project context has checked the Issue ACL and removed unreadable fields.
        return dict(service=source.get("issue_type"), employee_name=source.get("custom_portal_name"),
                    department=source.get("custom_portal_department"), status_locked=bool(owner and employee))
    if not owner and not (employee and frappe.db.exists("Employee", employee)
                          and frappe.has_permission("Employee", "read", doc=employee)):
        from helpdesk.utils import is_agent
        return dict(service=info["issue_type"]) if is_agent() else None
    return dict(service=info["issue_type"], employee_name=info["custom_portal_name"],
                department=info["custom_portal_department"], status_locked=bool(owner and employee))
