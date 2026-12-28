"""T33/T35 on localhost: an actual IMAP connection and a worker lost after Seen."""

from email import policy
from email.message import EmailMessage
import json
import os
from pathlib import Path
from secrets import token_hex
from socketserver import StreamRequestHandler, TCPServer
import subprocess
from threading import Thread

import frappe
from frappe.utils.password import remove_encrypted_password, set_encrypted_password

from . import browser, runner
from .receipts import RECEIPT, audit, stage

FOLDER = "Migration"
UID_VALIDITY = "441"
WORKER_EXIT = 75


class Mailbox(TCPServer):
    def __init__(self, messages):
        super().__init__(("127.0.0.1", 0), Session)
        self.messages = messages
        self.seen = set()
        self.connections = 0
        self.errors = []
        self.commands = []


class Session(StreamRequestHandler):
    def handle(self):
        self.request.settimeout(15)
        self.server.connections += 1
        self.wfile.write(b"* OK Synthetic mailbox\r\n")
        for line in self.rfile:
            tag, command, *arguments = line.strip().split(maxsplit=2)
            self.server.commands.append(command.decode())
            value = arguments[0] if arguments else b""
            response = b""
            status = b"OK"
            if command == b"CAPABILITY":
                response = b"* CAPABILITY IMAP4rev1\r\n"
            elif command in (b"SELECT", b"EXAMINE"):
                response = b"* 3 EXISTS\r\n"
            elif command == b"STATUS":
                response = b'* STATUS "Migration" (UIDVALIDITY 441 UIDNEXT 4)\r\n'
            elif command == b"UID":
                response, status = self.uid(value)
            elif command == b"LOGOUT":
                self.wfile.write(b"* BYE Closed\r\n" + tag + b" OK LOGOUT\r\n")
                return
            elif command != b"LOGIN":
                self.server.errors.append(command.decode("ascii", errors="replace"))
                status = b"BAD"
            self.wfile.write(response + tag + b" " + status + b" done\r\n")

    def uid(self, value):
        action, *args = value.split(maxsplit=2)
        if action == b"SEARCH":
            unseen = sorted({b"1", *self.server.messages} - self.server.seen)
            return b"* SEARCH " + b" ".join(unseen) + b"\r\n", b"OK"
        uid = args[0]
        if action == b"FETCH":
            raw = self.server.messages.get(uid)
            if raw is None:
                # A message can disappear between SEARCH and FETCH.
                return b"", b"NO"
            prefix = b"* " + uid + b" FETCH (UID " + uid + b" BODY[] {"
            return prefix + str(len(raw)).encode() + b"}\r\n" + raw + b" FLAGS ())\r\n", b"OK"
        if action == b"STORE" and args[1].upper() == b"+FLAGS (\\SEEN)":
            self.server.seen.add(uid)
            return b"", b"OK"
        self.server.errors.append(action.decode("ascii", errors="replace"))
        return b"", b"BAD"


def fixture_account(key, port):
    browser.guard()
    account = frappe.get_doc("Email Account", key)
    if (not key.startswith("HD-MIG-IMAP-") or account.email_id != key.lower() + "@example.invalid"
            or account.email_server != "127.0.0.1" or int(account.incoming_port) != port
            or account.enable_incoming or account.enable_outgoing or account.enable_auto_reply
            or len(account.imap_folder) != 1 or account.imap_folder[0].folder_name != FOLDER
            or account.imap_folder[0].append_to != "HD Ticket"):
        raise frappe.PermissionError
    account.enable_incoming = 1
    account.flags.validate_imap_pop_connection = True
    frappe.flags.update(initial_sync=True, mute_emails=True, in_test=True)
    frappe.conf.dinext_issue_inboxes = [key]
    frappe.conf.dinext_issue_writer = "helpdesk"
    return account


def pull_then_exit(key, port):
    """Only the disposable worker exits. The test supervisor owns fixture cleanup."""
    account = fixture_account(key, port)
    assert len(account.get_inbound_mails()) == 1
    os._exit(WORKER_EXIT)


def message(key, *, reply=False):
    address = key.lower() + "@example.invalid"
    mail = EmailMessage()
    mail["From"] = "sender-" + address
    mail["To"] = address
    mail["Subject"] = key
    mail["Message-ID"] = "<" + ("reply-" if reply else "") + address + ">"
    mail["Cc"] = "cc-" + address
    mail["Bcc"] = "bcc-" + address
    if reply:
        mail["In-Reply-To"] = "<" + address + ">"
    mail.set_content("Reply" if reply else "Root")
    return mail.as_bytes(policy=policy.SMTP)


def run():
    browser.guard()
    key = "HD-MIG-IMAP-" + token_hex(6)
    flags = {k: frappe.flags.get(k) for k in ("initial_sync", "mute_emails", "in_test")}
    config = {k: frappe.conf.get(k) for k in ("dinext_issue_inboxes", "dinext_issue_writer")}
    with Mailbox({b"2": message(key, reply=True), b"3": message(key)}) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            account = frappe.get_doc(
                doctype="Email Account", name=key, email_account_name=key,
                email_id=key.lower() + "@example.invalid", email_server="127.0.0.1",
                incoming_port=str(port), use_imap=1, auth_method="Basic", password="********",
                append_to="HD Ticket", email_sync_option="UNSEEN", enable_incoming=0,
                enable_outgoing=0, enable_auto_reply=0,
            )
            account.db_insert()
            account.append("imap_folder", {"folder_name": FOLDER, "append_to": "HD Ticket",
                                           "uidvalidity": UID_VALIDITY}).db_insert()
            set_encrypted_password("Email Account", key, token_hex(12))
            frappe.db.commit()

            account = fixture_account(key, port)
            frappe.conf.dinext_issue_writer = "freeze"
            assert not account.get_inbound_mails() and server.connections == 0
            worker = subprocess.run(
                ["bench", "--site", "localhost", "execute", __name__ + ".pull_then_exit",
                 "--args", json.dumps([key, port])],
                cwd=Path(frappe.get_site_path()).resolve().parent.parent,
                timeout=90, capture_output=True, text=True,
            )
            assert worker.returncode == WORKER_EXIT, (server.commands, worker.stderr[-2500:])
            assert server.seen == {b"2", b"3"} and not server.errors
            # Start a new read transaction after the other worker committed.
            frappe.db.rollback()
            assert audit(key)["pending"] == 2

            account = fixture_account(key, port)
            recovered = account.get_inbound_mails()
            assert len(recovered) == 1
            # A mailbox can replay a previously acknowledged message on resynchronization.
            server.seen.clear()
            repeated = account.get_inbound_mails()
            assert [mail.flags.delivery_key for mail in repeated] == [recovered[0].flags.delivery_key]
            assert server.seen == {b"2", b"3"} and audit(key)["accepted"] == 2
            runner.prepare()
            first = repeated[0].process()
            assert str(first.uid) == "3", ("wrong root UID", first.uid)
            assert first.bcc == "bcc-" + account.email_id and first.cc == "cc-" + account.email_id
            ready = stage(account, [])
            assert len(ready) == 1
            reply = ready[0].process()
            assert str(reply.uid) == "2", ("wrong reply UID", reply.uid)
            assert reply.in_reply_to == first.name and reply.reference_name == first.reference_name
            assert audit(key) == {"accepted": 2, "processed": 2, "pending": 0, "review": 0,
                                  "inconsistent": 0, "drained": True}
            assert not stage(account, [])
        finally:
            server.shutdown()
            thread.join()
            frappe.db.rollback()
            frappe.db.delete(RECEIPT, {"email_account": key})
            frappe.db.delete("IMAP Folder", {"parent": key, "parenttype": "Email Account"})
            remove_encrypted_password("Email Account", key)
            frappe.db.delete("Email Account", {"name": key, "email_id": key.lower() + "@example.invalid"})
            frappe.db.commit()
            frappe.flags.update(flags)
            frappe.conf.update(config)
    return True
