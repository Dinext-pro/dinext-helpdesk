"""T35: out-of-order MIME, interrupted processing, retries and content collisions."""
from email.message import EmailMessage
from unittest.mock import patch

import frappe

from . import browser, runner, runs
from .test_site import seed


def run():
    from helpdesk.overrides.email_account import CustomInboundMail
    from .receipts import stage, counts, audit, RECEIPT

    browser.guard()
    flags = {k: frappe.flags.get(k) for k in ("initial_sync", "mute_emails", "in_test")}
    conf = {k: frappe.conf.get(k) for k in ("dinext_issue_writer", "dinext_issue_inboxes")}
    try:
        frappe.flags.update(initial_sync=True, mute_emails=True, in_test=True)
        key = seed()
        runner.prepare()
        addr = key.lower() + "@example.invalid"
        account = frappe.get_doc(doctype="Email Account", name=key, email_id=addr, append_to="HD Ticket",
                                 enable_incoming=0, enable_outgoing=0, use_imap=0, enable_auto_reply=0)
        account.db_insert()
        frappe.conf.dinext_issue_inboxes = [key]
        frappe.conf.dinext_issue_writer = "freeze"
        history = frappe.get_doc(doctype="Communication", name=key + "-historical",
                                 reference_doctype="Issue", reference_name=key, content="Historical message")
        history.db_insert()
        assert runs.apply(key, [key])["complete"]
        hooks = frappe.get_hooks
        canonical = "helpdesk.issue_migration.receipts.process"
        legacy = "dinext_projects.helpdesk_migration.receipts.process"
        message = frappe._("Managed Issue inboxes require a single Helpdesk receipt handler.")
        for handlers in ([], [legacy], [legacy, canonical]):
            with patch.object(frappe, "get_hooks", side_effect=lambda hook=None, *args, **kwargs: (
                handlers if hook == "hd_inbound_receipt" else hooks(hook, *args, **kwargs)
            )):
                try:
                    runs.apply(key, [key], phase="activate")
                except frappe.ValidationError as exc:
                    assert str(exc) == message
                else:
                    raise AssertionError("Unusable receipt handler configuration allowed activation")
            assert runs.load(key).phase == "import"
            assert not runner.destination(key)
            assert not frappe.db.get_value(runner.JOURNAL, key, "active")
            assert frappe.db.get_value("Communication", history.name, "reference_doctype") == "Issue"
            assert runs.reconcile(key)["ok"]
        assert runs.apply(key, [key], phase="activate")["complete"]
        assert runs.reconcile(key)["ok"]
        assert runs.rollback(key, checkpoint=0)["complete"]
        frappe.conf.dinext_issue_writer = "helpdesk"

        def make(reply=False, content="Body"):
            message = EmailMessage()
            message["From"], message["To"] = "user-" + addr, addr
            message["Message-ID"] = "<" + ("reply-" if reply else "") + addr + ">"
            message["Subject"] = key
            message["Cc"] = "cc-" + addr
            message["Bcc"] = "bcc-" + addr
            if reply:
                message["In-Reply-To"] = "<" + addr + ">"
            message.set_content("<p>" + content + " Привет</p>", subtype="html")
            return CustomInboundMail(message.as_bytes(), account, uid=2 if reply else 1)

        account.enable_incoming = 1
        with patch.object(type(account), "get_incoming_server") as client, patch.object(frappe.db, "commit") as commit:
            frappe.conf.dinext_issue_writer = "freeze"
            assert account.get_inbound_mails() == []
            client.assert_not_called()
            frappe.conf.dinext_issue_writer = "helpdesk"
            server = client.return_value
            events = []
            commit.side_effect = lambda: events.append("commit")
            server._post_retrieve_cleanup.side_effect = lambda *args: events.append("ack")

            def fetch():
                server.latest_messages = [make(True).raw_message]
                server._post_retrieve_cleanup("2", 2)
                return dict(latest_messages=server.latest_messages, uid_list=["2"])

            server.get_messages.side_effect = fetch
            assert account.get_inbound_mails() == []
            client.return_value.get_messages.assert_called_once()
            client.return_value.logout.assert_called_once()
            assert events == ["commit", "ack", "commit"], events
            events.clear()
            commit.side_effect = RuntimeError("simulated failure")
            with patch.object(type(account), "log_error") as error:
                assert account.get_inbound_mails() == []
                error.assert_called_once()
            assert events == []
            account.use_imap = 1
            account.imap_folder = [frappe._dict(folder_name=f, append_to="HD Ticket", uidvalidity=1)
                                   for f in ("One", "Two")]
            server.select_imap_folder.side_effect = lambda folder: events.append(folder) or True
            server.get_messages.side_effect = lambda folder: fetch()
            commit.side_effect = lambda: events.append("commit")
            assert not account.get_inbound_mails()
            assert events == ["One", "commit", "ack", "Two", "commit", "ack", "commit"], events
            account.use_imap = 0
        account.enable_incoming = 0
        assert counts(key) == {"Pending": 1}
        root = stage(account, [make(), make()])
        assert len(root) == 1 and counts(key) == {"Pending": 2}
        frappe.db.savepoint("delivery")
        root[0].process()
        assert counts(key) == {"Pending": 1, "Processed": 1}
        frappe.db.rollback(save_point="delivery")
        assert counts(key) == {"Pending": 2}
        assert not frappe.db.exists("Communication", {"message_id": addr})
        first = stage(account, [])[0].process()
        assert root[0].process() is None
        assert first.bcc == "bcc-" + addr and first.cc == "cc-" + addr and "Привет" in first.content
        pending = stage(account, [make(True)])
        assert len(pending) == 1
        second = pending[0].process()
        assert second.in_reply_to == first.name and second.reference_name == first.reference_name
        assert not stage(account, [make(), make(True)])
        assert counts(key) == {"Processed": 2}
        assert audit(key) == {"accepted": 2, "processed": 2, "pending": 0, "review": 0,
                              "inconsistent": 0, "drained": True}
        frappe.db.savepoint("broken_reference")
        frappe.db.delete("Communication", {"name": second.name})
        assert audit(key)["inconsistent"] == 1 and not audit(key)["drained"]
        frappe.db.rollback(save_point="broken_reference")
        assert not frappe.db.exists(RECEIPT, {"email_account": key, "payload": ["is", "set"]})
        failing = make()
        raw = failing.raw_message.replace(b"Message-ID: <", b"Message-ID: <failed-")
        for attempt in range(5):
            retry = stage(account, [CustomInboundMail(raw, account, uid=3)])
            assert len(retry) == 1
        assert not stage(account, [])
        assert frappe.db.get_value(RECEIPT, retry[0].flags.delivery_key, "payload")
        assert not stage(account, [make(content="different")])
        assert counts(key) == {"Processed": 2, "Review": 2}
        from .intake import reverse_new
        frappe.conf.dinext_issue_writer = "freeze"
        try:
            reverse_new(first.reference_name)
        except frappe.ValidationError as exc:
            assert "unsettled" in str(exc)
        else:
            raise AssertionError("Unreviewed mail did not block rollback")
        assert frappe.db.exists("HD Ticket", first.reference_name)
        assert frappe.db.count("Communication", {"email_account": key, "sent_or_received": "Received"}) == 2
        from .receipts import retry_failed
        conflict = frappe.db.get_value(RECEIPT, {"email_account": key, "status": "Review", "attempts": 0})
        try:
            retry_failed(conflict)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Message-ID collision accepted for automated retry")
        retry_failed(retry[0].flags.delivery_key)
        assert counts(key) == {"Processed": 2, "Pending": 1, "Review": 1}
        frappe.conf.dinext_issue_writer = "helpdesk"
        recovered = stage(account, [])
        assert len(recovered) == 1 and recovered[0].process().name != first.name
        assert counts(key) == {"Processed": 3, "Review": 1}
        assert audit(key) == {"accepted": 4, "processed": 3, "pending": 0, "review": 1,
                              "inconsistent": 0, "drained": False}
    finally:
        frappe.flags.update(flags)
        frappe.conf.update(conf)
        frappe.db.rollback()
    return True
