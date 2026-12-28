"""Exercise the real Desk boot and routing endpoints on the main site."""
import re

import requests
import frappe

from . import browser, runner


def run():
    data = browser.seed(with_history=True)
    frappe.db.commit()
    try:
        client = requests.Session()
        site = "http://localhost:8000"
        result = client.post(site + "/api/method/login",
                             data={"usr":data["owner"],"pwd":data["password"]}, timeout=120)
        result.raise_for_status()
        resource = site + "/api/resource/HD%20Ticket/" + data["ticket"]
        direct = client.get(resource, timeout=160)
        direct.raise_for_status()
        assert direct.json()["data"]["subject"] == data["key"]
        portal = site + "/api/method/helpdesk.helpdesk.doctype.hd_ticket.api.get_one"
        history = client.get(portal, params={"name": data["ticket"]}, timeout=160)
        history.raise_for_status()
        messages = history.json()["message"]["communications"]
        assert len(messages) == 2 and "hidden-" + data["owner"] not in history.text
        assert frappe.db.get_value("Communication", data["key"] + "-sent", "bcc") == "hidden-" + data["owner"]
        direct_mail = client.get(site + "/api/resource/Communication/" + data["key"] + "-sent", timeout=160)
        assert direct_mail.status_code in (403, 404) or (
            direct_mail.status_code == 200 and "hidden-" + data["owner"] not in direct_mail.text)
        for prefix in ("/app/issue/", "/issues/", "/support-teaching/"):
            reply = client.get(site + prefix + data["key"], timeout=160, allow_redirects=False)
            reply.raise_for_status()
            assert reply.status_code == 302, (prefix, reply.status_code)
            assert reply.headers["Location"] == "/helpdesk/my-tickets/" + data["ticket"]
            assert "no-store" in reply.headers["Cache-Control"]
        result = client.get(site + "/api/method/helpdesk.issue_migration.runner.destination",
                            params={"key":data["key"]}, timeout=120)
        result.raise_for_status()
        assert result.json().get("message") == "/helpdesk/my-tickets/" + data["ticket"]
        browser.make_agent(data["key"])
        frappe.db.commit()
        reply = client.get(site + "/app/issue/" + data["key"], timeout=160, allow_redirects=False)
        assert reply.status_code == 302 and reply.headers["Location"] == "/helpdesk/tickets/" + data["ticket"]
        assert "no-store" in reply.headers["Cache-Control"]
        client.get(site + "/api/method/logout", timeout=120)
        peer = client.post(site + "/api/method/login",
                           data={"usr": data["other"], "pwd": data["password"]}, timeout=120)
        peer.raise_for_status()
        assert client.get(resource, timeout=160).status_code in (403, 404)
        lookup = client.get(site + "/api/method/helpdesk.issue_migration.runner.destination",
                            params={"key": data["key"]}, timeout=120)
        lookup.raise_for_status()
        assert not lookup.json().get("message")
    finally:
        frappe.db.rollback()
        browser.cleanup(data["key"])
        frappe.db.commit()
    return True


def status_channels():
    browser.guard()
    if not frappe.conf.mute_emails or frappe.conf.get("dinext_issue_writer"):
        raise frappe.PermissionError
    first, second = browser.seed(), browser.seed()
    browser.make_agent(first["key"])
    frappe.get_doc(doctype="Custom DocPerm", parent="Issue", parenttype="DocType",
                   parentfield="permissions", role="Migration " + first["key"],
                   read=1, write=1, if_owner=1, permlevel=0).db_insert()
    runner.rollback(second["key"])
    frappe.db.set_value("Issue", second["key"], {
        "owner": first["owner"], "raised_by": first["owner"], "project": first["key"],
    })
    second["ticket"] = runner.apply(second["key"])
    runner.activate(second["key"])
    frappe.clear_cache(doctype="Issue")
    frappe.db.commit()
    try:
        site = "http://localhost:8000"
        with requests.Session() as client:
            login = client.post(site + "/api/method/login", timeout=120,
                                data={"usr": first["owner"], "pwd": first["password"]})
            login.raise_for_status()
            boot = client.get(site + "/app", timeout=120)
            boot.raise_for_status()
            csrf = re.search(r'frappe\.csrf_token\s*=\s*"([^"]+)"', boot.text)
            assert csrf
            client.headers["X-Frappe-CSRF-Token"] = csrf.group(1)
            api = site + "/api/resource/HD%20Ticket/"
            primary, blocked = api + first["ticket"], api + second["ticket"]

            def update(url, **fields):
                reply = client.put(url, json=fields, timeout=120)
                assert reply.ok, (reply.status_code, reply.json().get("exc_type"))
                return reply.json()["data"]

            def record(url):
                response = client.get(url, timeout=120)
                response.raise_for_status()
                return response.json()["data"]

            for status in ("Replied", "On Hold", "Open"):
                changed = update(primary, status=status)
                assert changed["status"] == status
                if status == "On Hold":
                    assert changed["status_category"] == "Paused"
            for status in ("Resolved", "Closed"):
                denied = client.put(primary, json={"status": status}, timeout=120)
                assert denied.json().get("exc_type") == "ValidationError"
                assert "A resolution is required." in denied.text
                assert record(primary)["status"] == "Open"
            result = update(primary, status="Resolved", resolution_details="Confirmed resolution")
            assert result["status"] == "Resolved" and result["resolution_date"]
            reopened = update(primary, status="Open")
            assert reopened["status"] == "Open" and not reopened.get("resolution_date")

            denied = client.put(blocked, json={"status": "Closed"}, timeout=120)
            error = denied.json()
            assert error.get("exc_type") == "ValidationError" and "A resolution is required." in denied.text, (
                denied.status_code, error.get("exc_type"), error.get("_server_messages"),
            )
            response = client.post(
                site + "/api/method/frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
                json={"doctype": "HD Ticket", "docnames": [first["ticket"], second["ticket"]],
                      "action": "update", "data": {"status": "Closed"}},
                timeout=120,
            )
            response.raise_for_status()
            assert response.json()["message"] == [second["ticket"]]
            assert record(primary)["status"] == "Closed"
            assert update(primary, status="Open")["status"] == "Open"
            response = client.post(
                site + "/api/method/helpdesk.api.ticket.bulk_edit",
                json={"ticket_ids": [first["ticket"], second["ticket"]], "data": {"status": "Closed"}},
                timeout=120,
            )
            response.raise_for_status()
            assert response.json()["message"] == {"failed": [second["ticket"]]}
            closed, unchanged = record(primary), record(blocked)
            assert closed["status"] == "Closed" and closed["resolution_date"]
            assert unchanged["status"] == "Open" and not unchanged.get("resolution_date")
        frappe.db.rollback()
        runner.reverse_delta(first["key"])
        runner.rollback(first["key"])
        original = frappe.get_doc("Issue", first["key"])
        assert original.status == "Closed" and original.resolution_details == "Confirmed resolution"
        assert str(original.sla_resolution_date) == closed["resolution_date"]
        frappe.db.commit()
    finally:
        frappe.db.rollback()
        if frappe.db.exists(runner.JOURNAL, {"source_id": second["key"], "active": 1}):
            runner.reverse_delta(second["key"])
        runner.rollback(second["key"])
        frappe.db.set_value("Issue", second["key"], "project", second["key"], update_modified=False)
        for data in (second, first):
            browser.cleanup(data["key"])
            frappe.db.delete("Version", {"ref_doctype": "HD Ticket", "docname": data["ticket"]})
            frappe.db.delete("Version", {"ref_doctype": "Issue", "docname": data["key"]})
        frappe.db.commit()
    return True
