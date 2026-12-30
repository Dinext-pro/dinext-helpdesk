"""Run Helpdesk browser acceptance with a loopback-only SMTP sink."""

from argparse import ArgumentParser
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
import os
from pathlib import Path
import re
from socketserver import StreamRequestHandler, ThreadingTCPServer
import subprocess
from threading import Thread


SENDER = re.compile(r"mail-(hd-mig-[0-9a-f]{12})@example\.invalid")


class Sink(ThreadingTCPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), SmtpSession)
        self.messages = []


class SmtpSession(StreamRequestHandler):
    def handle(self):
        self.request.settimeout(15)
        self.reply(b"220 Loopback test sink")
        sender = recipient = None
        for line in self.rfile:
            command, _, argument = line.rstrip(b"\r\n").partition(b" ")
            command = command.upper()
            address = parseaddr(argument.decode("ascii", errors="replace").partition(":")[2])[1]
            if command in (b"EHLO", b"HELO", b"NOOP"):
                self.reply(b"250 localhost")
            elif command == b"MAIL":
                sender = SENDER.fullmatch(address)
                recipient = None
                self.reply(b"250 Sender accepted" if sender else b"553 Only synthetic senders are accepted")
            elif command == b"RCPT":
                expected = sender[1] + "-owner@example.invalid" if sender else None
                recipient = address if address == expected else None
                self.reply(b"250 Recipient accepted" if recipient else b"550 Recipient outside the fixture")
            elif command == b"DATA" and sender and recipient:
                self.reply(b"354 Send data")
                message = bytearray()
                for data in self.rfile:
                    if data == b".\r\n":
                        self.server.messages.append((sender[1], recipient, bytes(message)))
                        self.reply(b"250 Message captured")
                        sender = recipient = None
                        break
                    message.extend(data[1:] if data.startswith(b"..") else data)
                    if len(message) > 1024 * 1024:
                        self.reply(b"552 Message exceeds test limit")
                        return
            elif command == b"RSET":
                sender = recipient = None
                self.reply(b"250 Reset")
            elif command == b"QUIT":
                self.reply(b"221 Closed")
                return
            else:
                self.reply(b"503 Invalid command or envelope")

    def reply(self, line):
        self.wfile.write(line + b"\r\n")


def verify(messages):
    assert len(messages) == 1, f"Expected one SMTP delivery, captured {len(messages)}"
    key, recipient, raw = messages[0]
    message = BytesParser(policy=policy.default).parsebytes(raw)
    assert parseaddr(message["From"])[1] == f"mail-{key}@example.invalid"
    assert parseaddr(message["Reply-To"])[1] == f"mail-{key}@example.invalid"
    assert parseaddr(message["To"])[1] == recipient
    assert message["Message-ID"]
    assert str(message["In-Reply-To"]).lower() == f"<{key}-reply@example.invalid>"
    assert not message["Bcc"]
    text = message.get_body(("plain", "html"))
    assert text and "agent SMTP reply" in text.get_content()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Run the full Helpdesk browser suite")
    options = parser.parse_args()
    project = Path(__file__).resolve().parent.parent
    bench = project.parent.parent
    configured_cypress = os.environ.get("DINEXT_TEST_CYPRESS")
    cypress = Path(configured_cypress) if configured_cypress else bench / "apps/frappe/node_modules/.bin/cypress"
    if not cypress.is_file() or not os.access(cypress, os.X_OK):
        raise SystemExit(f"Cypress is unavailable at {cypress}")
    command = ["xvfb-run", "-a", str(cypress), "run", "--project", str(project),
               "--config-file", "cypress.helpdesk.config.js"]
    if not options.all:
        command.extend(("--spec", str(project / "cypress/integration/helpdesk_smtp.js")))
    with Sink() as smtp:
        thread = Thread(target=smtp.serve_forever, daemon=True)
        thread.start()
        env = {**os.environ, "DEV_SERVER": "1", "DINEXT_TEST_SMTP_PORT": str(smtp.server_address[1])}
        env["DINEXT_TEST_HELPDESK_ALL"] = "1" if options.all else "0"
        env.pop("DINEXT_TEST_HELPDESK_GROUP", None)
        try:
            if options.all:
                # Give bulk closure a fresh renderer and allow CI to use Chrome for it.
                bulk_browser = env.get("DINEXT_TEST_BULK_BROWSER", "electron")
                failed = []
                for group, browser in (("main", "electron"), ("bulk", bulk_browser)):
                    group_env = {**env, "DINEXT_TEST_HELPDESK_GROUP": group}
                    result = subprocess.run([*command, "--browser", browser], cwd=bench, env=group_env)
                    if result.returncode:
                        failed.append(group)
                if failed:
                    raise SystemExit("Helpdesk browser checks failed in " + ", ".join(failed))
            else:
                subprocess.run([*command, "--browser", "electron"], cwd=bench, env=env, check=True)
            verify(smtp.messages)
            print("SMTP envelope, Message-ID, In-Reply-To and one delivery verified")
        finally:
            smtp.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
