"""Use a single assignment queue for each site-local internal service."""
import ast
from contextlib import contextmanager

import frappe

from .internal import stored


def scope(condition):
    """Accept only two exact literal comparisons. Do not evaluate arbitrary site code."""
    try:
        expr = ast.parse(condition or "", mode="eval").body
        if not isinstance(expr, ast.BoolOp) or not isinstance(expr.op, ast.And) or len(expr.values) != 2:
            return
        result = {}
        for part in expr.values:
            if (not isinstance(part, ast.Compare) or not isinstance(part.left, ast.Name)
                    or len(part.ops) != 1 or not isinstance(part.ops[0], ast.Eq)):
                return
            value = ast.literal_eval(part.comparators[0])
            if not isinstance(value, str):
                return
            result[part.left.id] = value
        if set(result) == {"company", "issue_type"}:
            return result
    except (ValueError, SyntaxError):
        return


def rules(company):
    selected = {}
    for rule in frappe.get_all("Assignment Rule", filters={"document_type": "Issue", "disabled": 0,
                               "rule": "Round Robin"}, fields=["name", "assign_condition"],
                               order_by="priority desc, name asc"):
        values = scope(rule.assign_condition)
        if values and values["company"] == company:
            selected.setdefault(values["issue_type"], rule.name)
    return selected


def readiness():
    """Operator-only check. Keep recipients, service labels and cursors out of output."""
    from .internal import policy
    from .runner import digest, operator
    operator()
    company, services = policy()
    selected = rules(company) if services else {}
    agents = set(frappe.get_all("HD Agent", filters={"is_active": 1}, pluck="user"))
    members, evidence, empty = set(), [], 0
    for service in services:
        if service not in selected:
            continue
        rule = frappe.get_doc("Assignment Rule", selected[service])
        users = [row.user for row in rule.users]
        members.update(users)
        empty += not any(user in agents and frappe.db.get_value("User", user, "enabled") for user in users)
        evidence.append([service, rule.name, rule.priority, rule.assign_condition, rule.close_condition,
                         rule.unassign_condition, rule.get_assignment_days(), users, rule.last_user])
    return dict(services=len(services), matched=len(evidence), members=len(members),
                active_agents=len(members & agents), queues_without_agents=empty,
                fingerprint=digest([company, services, evidence]))


def registering(doc):
    pending = frappe.flags.get("dinext_internal_insert")
    return pending is doc or bool(pending and pending.name and str(pending.name) == str(doc.name))


@contextmanager
def assignment_scope(doc):
    """Run the legacy queue once around the normal HD Ticket update hooks."""
    creating = registering(doc)
    info = None if creating else stored(doc.name)
    previous = frappe.flags.get("dinext_internal_queue")
    frappe.flags.dinext_internal_queue = creating or bool(info)
    try:
        yield
        if info and not (frappe.flags.in_patch or frappe.flags.in_install or frappe.flags.in_setup_wizard):
            apply(doc, info)
    finally:
        frappe.flags.dinext_internal_queue = previous


@frappe.whitelist()
def bulk_apply(doctype: str, docnames: str | list[str]):
    from frappe.automation.doctype.assignment_rule.assignment_rule import bulk_apply as apply_native

    if doctype != "HD Ticket":
        return apply_native(doctype, docnames)
    ordinary = []
    for name in frappe.parse_json(docnames):
        if info := stored(name):
            ticket = frappe.get_doc("HD Ticket", name, for_update=True)
            ticket.check_permission()
            apply(ticket, info)
        else:
            ordinary.append(name)
    if ordinary:
        return apply_native(doctype, ordinary)


def apply(doc, info=None):
    if doc.doctype != "HD Ticket":
        return False
    # Intake registers the immutable snapshot only after insert. Dispatch then.
    if registering(doc):
        return True
    info = info or stored(doc.name)
    if not info:
        return False
    name = rules(info["company"]).get(info["issue_type"])
    if not name:
        return True
    rule = frappe.get_doc("Assignment Rule", name, for_update=True)
    if rule.disabled or rule.is_rule_not_applicable_today():
        return True
    from frappe.automation.doctype.assignment_rule.assignment_rule import get_assignments, reopen_closed_assignment
    values = doc.as_dict()
    if get_assignments(values):
        if rule.safe_eval("close_condition", values):
            rule.close_assignments(values)
        elif doc.status == "Open":
            reopen_closed_assignment(doc)
        return True
    if doc.status != "Open":
        return True
    enabled = set(frappe.get_all("HD Agent", filters={"is_active": 1}, pluck="user"))
    candidates = [row for row in rule.users if row.user in enabled and frappe.db.get_value("User", row.user, "enabled")
                  and frappe.has_permission("HD Ticket", "read", doc=doc, user=row.user)]
    if candidates:
        # Use the source queue under the same lock. Only the cursor is persisted.
        rule.users = candidates
        rule.flags.dinext_keep_assignment_order = True
        rule.do_assignment(values)
    return True
