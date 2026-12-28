"""Local D19, with an Employee that exists only inside this transaction."""
import frappe

from . import browser, runner
from .intake import reverse_new
from .test_portal import denied


def run():
    browser.guard()
    from . import internal, portal
    from helpdesk.helpdesk.doctype.hd_ticket.api import get_one
    from frappe.desk.search import search_link
    from frappe.www.printview import validate_print_permission
    from .inventory import build_manifest

    flags = frappe.flags.copy()
    writer = frappe.conf.get("dinext_issue_writer")
    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        runner.prepare()
        company, services = internal.policy()
        assert services and company
        data = browser.seed()
        owner, peer, key = data["owner"], data["other"], data["key"]
        runner.rollback(key)
        issue = frappe.get_doc("Issue", key)
        issue.issue_type = services[0]
        issue.company = key
        denied(lambda: runner.projection(issue))
        issue.company = company
        for kind in services:
            issue.issue_type = kind
            assert runner.projection(issue)["ticket_type"] is None
        issue.issue_type = key
        denied(lambda: runner.projection(issue))
        history = dict(company=company, issue_type=services[0], custom_portal_employee=key,
                       custom_portal_name="Historical", custom_portal_department=None, raised_by=peer)
        frappe.db.set_value("Issue", key, history.copy())
        manifest = build_manifest(project=key)
        assert manifest["internal"] == {"total": 1, "empty_custom_portal_department": 1}
        assert not manifest["unknown"]
        name = runner.apply(key)
        runner.activate(key)
        doc = frappe.get_doc("HD Ticket", name)
        assert doc.owner == owner and doc.raised_by == peer and not doc.ticket_type
        frappe.set_user(owner)
        doc.update(dict(status="Closed", raised_by=owner, custom_portal_name="Fake"))
        assert internal.protect(doc)
        assert doc.status == "Open" and doc.raised_by == peer
        frappe.set_user(peer)
        denied(lambda: get_one(name))
        assert not frappe.has_permission("HD Ticket", "export", doc=doc)
        assert not frappe.has_permission(runner.JOURNAL, "read", doc=key)
        assert not search_link("HD Ticket", name, filters={"name": name})
        prior = getattr(frappe.local, "form_dict", None)
        try:
            frappe.local.form_dict = frappe._dict()
            denied(lambda: validate_print_permission(doc))
        finally:
            frappe.local.form_dict = prior
        frappe.set_user("Administrator")
        runner.rollback(key)
        for k, v in history.items():
            assert frappe.db.get_value("Issue", key, k) == v, k
        frappe.conf.dinext_issue_writer = "helpdesk"
        frappe.set_user(owner)
        args = dict(route="issues", subject=key, description=key, priority="Высокий",
                    request_id=key, service=services[0])
        denied(lambda: portal.submit(**args))
        frappe.get_doc(doctype="Employee", name=key, employee_name="Original", company=company,
                       user_id=owner, status="Inactive").db_insert()
        denied(lambda: portal.submit(**args))
        frappe.db.set_value("Employee", key, "status", "Active")
        assert services[0] in portal.describe("issues")["services"]
        denied(lambda: portal.submit(**dict(args, service=key)))
        target = portal.submit(**args)["name"]
        assert portal.submit(**args)["name"] == target
        denied(lambda: portal.submit(**dict(args, service="")))
        frappe.db.set_value("Employee", key, dict(employee_name="Changed", department=key))
        assert get_one(target)["internal_service"]["employee_name"] == "Original"
        ticket = frappe.get_doc("HD Ticket", target)
        assert not ticket.ticket_type and ticket.owner == ticket.raised_by == owner
        assert ticket.status == "Open"
        ticket.update(dict(status="Closed", raised_by=peer, custom_portal_name="Fake",
                           custom_portal_employee="Fake", custom_portal_department="Fake"))
        ticket.save()
        ticket.reload()
        assert ticket.status == "Open" and ticket.raised_by == owner
        assert internal.stored(target)["custom_portal_name"] == "Original"
        assert not any(ticket.meta.has_field(f) for f in internal.FIELDS)
        assert not frappe.db.exists("Communication", {"reference_doctype": "HD Ticket",
                                    "reference_name": target, "content": ["like", "%Original%"]})
        frappe.set_user(peer)
        denied(lambda: get_one(target))
        frappe.set_user("Administrator")
        frappe.get_doc(doctype="Has Role", parent=peer, parenttype="User",
                       parentfield="roles", role="Agent").db_insert()
        frappe.get_doc(doctype="HD Agent", name=peer, user=peer, agent_name=key, is_active=1).db_insert()
        frappe.clear_cache(user=peer)
        frappe.set_user(peer)
        ticket.reload()
        ticket.update(dict(raised_by=peer, status="On Hold", custom_portal_employee="Fake"))
        ticket.save()
        ticket.reload()
        assert ticket.status == "On Hold" and ticket.raised_by == owner and not ticket.ticket_type
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = "freeze"
        result = frappe.get_doc("Issue", reverse_new(target))
        assert result.company == company and result.issue_type == services[0]
        assert result.custom_portal_employee == key and not result.custom_portal_department
        assert result.custom_portal_name == "Original" and result.raised_by == owner
        assert result.owner == owner and result.status == "On Hold"
    finally:
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = writer
        frappe.flags.update(flags)
        frappe.db.rollback()
    return True
