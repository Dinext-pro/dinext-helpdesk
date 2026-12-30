"""T64: active Helpdesk ticket read is independent of direct Channel Conversation access."""
from contextlib import ExitStack
import json
import os
import subprocess

import frappe
import requests

from . import browser, runner, runs
from .test_channels import CHAT, FIELD


def run():
    browser.guard()
    assert frappe.get_meta("HD Ticket").get_field(FIELD).options == CHAT
    data = browser.seed()
    key, owner, peer = data["key"], data["owner"], data["other"]
    site = "http://localhost:8000"
    writer = frappe.conf.get("dinext_issue_writer")
    runner.rollback(key)
    doc = frappe.new_doc("HD Ticket")
    doc.update(dict(subject=key, owner=owner, raised_by=owner, status="Open", status_category="Open"))
    doc.set(FIELD, key)
    doc.generate_key()
    doc.db_insert()
    ticket = str(doc.name)
    frappe.db.set_value("HD Ticket", ticket, "owner", owner, update_modified=False)
    handle = key + "-private"
    frappe.get_doc(doctype=CHAT, name=key, status="closed", gateway=key, contact_handle=handle,
                   channel="telegram", handoff_doctype="HD Ticket", handoff_name=ticket).db_insert()
    share = frappe.get_doc(doctype="DocShare", share_doctype=CHAT, share_name=key, user=peer, read=1)
    share.db_insert()
    frappe.db.commit()
    try:
        with ExitStack() as stack:
            users = {}
            for user in (owner, peer):
                client = stack.enter_context(requests.Session())
                client.post(site + "/api/method/login", data={"usr": user, "pwd": data["password"]},
                            timeout=120).raise_for_status()
                users[user] = client

            def verify():
                item = users[owner].get(site + "/api/resource/HD%20Ticket/" + ticket, timeout=120)
                item.raise_for_status()
                assert item.json()["data"]["subject"] == key and handle not in item.text
                url = site + "/api/resource/Channel%20Conversation/" + key
                denied = users[owner].get(url, allow_redirects=False, timeout=120)
                assert denied.status_code in (403, 404) and handle not in denied.text
                allowed = users[peer].get(url, timeout=120)
                allowed.raise_for_status()
                assert allowed.json()["data"]["contact_handle"] == handle
                assert frappe.db.get_value("HD Ticket", ticket, FIELD) == key

            verify()
            imported = runs.apply(key, [key])
            frappe.db.commit()
            command = subprocess.run(["bench", "--site", "localhost", "execute",
                                      "helpdesk.issue_migration.runs.reconcile",
                                      "--args", json.dumps([key])], cwd=os.path.abspath(".."),
                                     capture_output=True, text=True, timeout=150, check=True)
            result = json.loads(command.stdout.strip().splitlines()[-1])
            assert result["ok"], list(k for k, v in result["native"].items() if v)
            assert runs.apply(key, [key]) == imported
            assert frappe.db.get_value(runner.JOURNAL, key, "ticket_id") != ticket
            runs.apply(key, [key], phase="activate")
            frappe.db.commit()
            verify()
            frappe.conf.dinext_issue_writer = "freeze"
            runs.rollback(key, 0)
            frappe.db.commit()
            verify()
            assert runs.reconcile(key)["ok"]
    finally:
        frappe.db.rollback()
        frappe.conf.dinext_issue_writer = writer
        cleanup(key, ticket)
    return True


def cleanup(key, ticket):
    browser.guard()
    from .browser_split import check
    check(key)
    owner, peer = browser.users(key)
    target = {"name": str(ticket), "subject": key, FIELD: key, "raised_by": owner,
              "owner": ["in", ["Administrator", owner]]}
    chat = {"name": key, "gateway": key, "contact_handle": key + "-private",
            "handoff_doctype": "HD Ticket", "handoff_name": str(ticket)}
    share = {"share_doctype": CHAT, "share_name": key, "user": peer}
    if not (frappe.db.exists("HD Ticket", target) and frappe.db.exists(CHAT, chat)
            and frappe.db.count("DocShare", share) == 1):
        raise frappe.ValidationError("Check changed channel test ticket")
    frappe.db.delete("DocShare", share)
    frappe.db.delete(CHAT, chat)
    frappe.db.delete("HD Ticket", target)
    row = runs.load(key)
    if row:
        if row.manifest["order"] != [key]:
            raise frappe.PermissionError
        frappe.db.delete(runs.RUN, {"name": key})
    browser.cleanup(key)
    frappe.db.commit()
    return True
