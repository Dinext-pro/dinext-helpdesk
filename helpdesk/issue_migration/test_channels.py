"""T55/T64: native tickets, channel handoffs and explicit conversation grants."""
import frappe

from . import browser, runner
from .inventory import native_baseline
from .test_portal import denied

CHAT = "Channel Conversation"
FIELD = "huf_channel_conversation"


def verify_access(ticket, conversation, user, reader):
    from frappe.client import get

    try:
        frappe.set_user(user)
        assert str(get("HD Ticket", ticket)["name"]) == ticket
        denied(lambda: get(CHAT, conversation))
        assert not frappe.has_permission(CHAT, "read", doc=conversation)
        frappe.set_user(reader)
        assert get(CHAT, conversation)["name"] == conversation
        assert not frappe.has_permission(CHAT, "write", doc=conversation)
    finally:
        frappe.set_user("Administrator")


def counts():
    return {kind: frappe.db.count(kind) for kind in (CHAT, "Channel Outbox", "Gateway Event", "Email Queue")}


def run():
    browser.guard()
    assert frappe.get_meta("HD Ticket").get_field(FIELD).options == CHAT
    try:
        runner.prepare()
        data = browser.seed()
        key, owner, peer = data["key"], data["owner"], data["other"]
        runner.rollback(key)
        native = []
        for index in range(2):
            status = key + "-" + str(index)
            frappe.get_doc(doctype="HD Ticket Status", name=status, label_agent=status, label_customer=status,
                           category="Open", enabled=1, color="Orange").db_insert()
            ticket = frappe.new_doc("HD Ticket")
            ticket.update(dict(subject=key, status=status, status_category="Open", raised_by=owner, owner=owner))
            ticket.generate_key()
            if not index:
                ticket.set(FIELD, key)
            ticket.db_insert()
            native.append(str(ticket.name))
        for i, name in enumerate(native):
            frappe.get_doc(doctype=CHAT, name=key + ("-handoff" if i else ""), gateway=key,
                           channel="telegram", contact_handle=key + str(i), status="handed_off",
                           handoff_doctype="HD Ticket", handoff_name=name).db_insert()
        share = frappe.get_doc(doctype="DocShare", share_doctype=CHAT, share_name=key,
                               user=peer, read=1, write=0, share=0)
        share.db_insert()
        verify_access(native[0], key, owner, peer)
        before = native_baseline()
        marker = runner.digest(key)
        assert marker in before["channels"]["conversations"]
        assert runner.digest(key + "-handoff") in before["channels"]["conversations"]
        assert not before["channels"]["missing"]
        assert key not in runner.encode(before)
        messages = counts()
        for dt, name, field, changed in (
            (CHAT, key, "status", "closed"),
            (CHAT, key + "-handoff", "status", "closed"),
            ("DocShare", share.name, "write", 1),
        ):
            value = frappe.db.get_value(dt, name, field)
            frappe.db.set_value(dt, name, field, changed, update_modified=False)
            assert native_baseline()["channels"] != before["channels"]
            frappe.db.set_value(dt, name, field, value, update_modified=False)
        frappe.db.set_value("HD Ticket", native[0], FIELD, key + "-missing", update_modified=False)
        assert runner.digest(key + "-missing") in native_baseline()["channels"]["missing"]
        frappe.db.set_value("HD Ticket", native[0], FIELD, key, update_modified=False)
        target = runner.apply(key)
        assert target not in native and runner.apply(key) == target
        assert not frappe.db.get_value("HD Ticket", target, FIELD)
        runner.activate(key)
        assert native_baseline() == before
        verify_access(native[0], key, owner, peer)
        assert counts() == messages
        runner.rollback(key)
        runner.rollback(key)
        assert native_baseline() == before and counts() == messages
        assert frappe.db.get_value("HD Ticket", native[0], FIELD) == key
        assert not frappe.db.get_value("HD Ticket", native[1], FIELD)
        verify_access(native[0], key, owner, peer)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
    return True
