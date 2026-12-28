"""Exercise every active site scope with synthetic agent candidates and real ToDo inserts."""
import frappe

from . import browser, internal, runner
from .intake import reverse_new


def run():
    browser.guard()
    from unittest.mock import patch
    from . import portal, rotation
    from frappe.automation.doctype.assignment_rule import assignment_rule as stock

    flags = {k: frappe.flags.get(k) for k in ("in_test", "initial_sync", "mute_emails")}
    writer = frappe.conf.get("dinext_issue_writer")
    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        runner.prepare()
        data = browser.seed()
        key, owner, peer = data["key"], data["owner"], data["other"]
        runner.rollback(key)
        company, kinds = internal.policy()
        assert kinds
        rules = rotation.rules(company)
        assert set(kinds) == set(rules)
        baseline = rotation.readiness()
        assert baseline["active_agents"] == 0
        assert baseline["matched"] == baseline["queues_without_agents"] == len(kinds)
        frappe.db.set_value("Issue", key, dict(company=company, issue_type=kinds[0]))
        before = frappe.db.get_value("Assignment Rule", rules[kinds[0]], "last_user")
        historical = runner.apply(key)
        assert not assignments(historical)
        assert frappe.db.get_value("Assignment Rule", rules[kinds[0]], "last_user") == before
        runner.rollback(key)
        frappe.get_doc(doctype="Employee", name=key, employee_name=key, company=company,
                       user_id=owner, status="Active").db_insert()
        frappe.conf.dinext_issue_writer = "helpdesk"
        frappe.set_user(owner)
        args = dict(route="issues", subject=key, description=key, priority="Средний", request_id=key,
                    service=kinds[0])
        target = portal.submit(**args)["name"]
        assert not assignments(target)
        frappe.set_user("Administrator")
        ticket = frappe.get_doc("HD Ticket", target)
        competing = frappe.get_doc(
            doctype="Assignment Rule", name=key + "-generic", document_type="HD Ticket", rule="Round Robin",
            description=key, priority=100, assign_condition="True", close_condition="False",
        )
        competing.db_insert()
        competing.append("users", {"user": "Administrator"}).db_insert()
        original_map = stock.get_doctype_map

        def generic_rules(doctype, name, **kwargs):
            if doctype == "Assignment Rule" and name == "HD Ticket":
                return [{"name": competing.name}]
            return original_map(doctype, name, **kwargs)

        with patch.object(stock, "get_doctype_map", side_effect=generic_rules):
            for team in ("Billing", "Product Experts"):
                ticket.agent_group = team
                ticket.run_method("on_update")
                assert not assignments(target)
            ordinary = frappe.get_doc(doctype="HD Ticket", subject=key + " ordinary", status="Open")
            ordinary.generate_key()
            ordinary.db_insert()
            ordinary.run_method("on_update")
            assert assignments(ordinary.name) == ["Administrator"]
        assert frappe.db.get_value("Assignment Rule", rules[kinds[0]], "last_user") == before
        browser.make_agent(key)
        frappe.get_doc(doctype="Has Role", parent=peer, parenttype="User",
                       parentfield="roles", role="Agent").db_insert()
        frappe.get_doc(doctype="HD Agent", name=peer, user=peer, agent_name=key, is_active=1).db_insert()
        frappe.clear_cache(user=peer)
        frappe.get_doc(doctype="User Group", name=key, user_group_name=key).db_insert()
        for user in (owner, peer):
            frappe.get_doc(doctype="User Group Member", parent=key, parenttype="User Group",
                           parentfield="user_group_members", user=user).db_insert()
        # Never change source rules or their positions, even in the uncommitted transaction.
        for index, service in enumerate(kinds):
            source = frappe.get_doc("Assignment Rule", rules[service])
            name = key + "-" + str(index)
            rule = frappe.copy_doc(source)
            rule.name = name
            rule.priority = source.priority - 1
            rule.last_user = None
            rule.set("users", [])
            rule.db_insert()
            for n, user in enumerate((owner, peer), 1):
                rule.append("users", {"user": user, "idx": n}).db_insert()
            with (patch.object(rotation, "rules", return_value={service: name}),
                  patch.object(stock, "get_doctype_map", side_effect=generic_rules)):
                for seq, user in enumerate((owner, peer)):
                    frappe.set_user(owner)
                    result = portal.submit(**dict(args, request_id=name + str(seq), service=service))["name"]
                    frappe.set_user("Administrator")
                    ticket = frappe.get_doc("HD Ticket", result)
                    assert assignments(result) == [user], "Submission did not use the internal queue"
                    ticket.agent_group = "Billing"
                    ticket.run_method("on_update")
                    assert assignments(result) == [user], {
                        "service_index": index, "round": seq,
                        "current": ["first" if assignee == owner else "second" if assignee == peer else "other"
                                    for assignee in assignments(result)],
                    }
                    assert frappe.db.get_value("Assignment Rule", name, "last_user") == user
                    if not index and not seq:
                        ticket.status = "Resolved"
                        ticket.run_method("on_update")
                        assert not assignments(result)
                        ticket.run_method("on_update")
                        assert not assignments(result)
                        ticket.status = "Open"
                        frappe.db.set_value("HD Ticket", ticket.name, "status", "Open", update_modified=False)
                        rotation.bulk_apply("HD Ticket", [str(ticket.name)])
                        assert assignments(result) == [owner]
                        assert frappe.db.get_value("Assignment Rule", name, "last_user") == owner
                    if not index and seq:
                        frappe.conf.dinext_issue_writer = "freeze"
                        restored = reverse_new(result)
                        doc = frappe.get_doc("Issue", restored)
                        assert [row.user_group for row in doc.custom_z_user_group] == [key]
                        assert frappe.db.exists("ToDo", dict(reference_type="Issue", reference_name=restored,
                                                            allocated_to=user))
                        assert frappe.db.get_value("Assignment Rule", name, "last_user") == peer
                        frappe.conf.dinext_issue_writer = "helpdesk"
        assert baseline == rotation.readiness()
    finally:
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = writer
        frappe.flags.update(flags)
        frappe.db.rollback()
    return True


def assignments(name):
    return frappe.get_all("ToDo", filters=dict(reference_type="HD Ticket", reference_name=name, status="Open"),
                          pluck="allocated_to")
