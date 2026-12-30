"""D08: historical delivery metadata survives transfer without enqueuing any messages."""
import frappe

from . import browser, runner
from .test_site import seed


def queue(key, reference, name, communication=None):
    row = frappe.get_doc(doctype="Email Queue", name=key, status="Sent",
                         message_id=f"<{key}@example.invalid>", message="Synthetic MIME " + key,
                         sender="owner@example.invalid", reference_doctype=reference, reference_name=name,
                         communication=communication)
    row.db_insert()
    for suffix in ("to", "cc"):
        row.append("recipients", {"recipient": suffix + "@example.invalid", "status": "Sent"}).db_insert()
    return frappe.get_doc("Email Queue", key)


def rejected(action, key):
    try:
        action(key)
    except frappe.ValidationError:
        return
    raise AssertionError("Unreconciled mail queue accepted")


def run():
    browser.guard()
    from .inventory import build_manifest
    try:
        key = seed()
        mail = frappe.get_doc(doctype="Communication", name=key, reference_doctype="Issue",
                              reference_name=key, communication_type="Communication", communication_medium="Email",
                              sent_or_received="Sent", sender="owner@example.invalid", recipients="to@example.invalid",
                              cc="cc@example.invalid", message_id=f"<{key}@example.invalid>", content=key)
        mail.db_insert()
        direct = queue(key, "Issue", key, key)
        indirect = queue(key + "-cc", "Communication", key, key)
        unrelated = queue(key + "-other", "Project", key)
        baseline = [r.as_dict() for r in (direct, indirect, unrelated)]
        first = runner.dry_run(key)
        assert first == runner.dry_run(key) and first["mail_queue"] == 2
        manifest = build_manifest(project=key)
        assert manifest["mail_queue"] == 2 and not manifest["unsettled"]
        frappe.db.set_value("Email Queue", indirect.name, "status", "Partially Sent", update_modified=False)
        assert not runner.dry_run(key)["ready"]
        assert build_manifest(project=key)["unsettled"] == 1
        rejected(runner.apply, key)
        frappe.db.set_value("Email Queue", indirect.name, "status", "Sent", update_modified=False)
        assert build_manifest(project=key) == manifest
        ticket = runner.apply(key)
        assert runner.apply(key) == ticket
        runner.move_links(key)
        recipient = direct.recipients[0].name
        frappe.db.set_value("Email Queue Recipient", recipient, "status", "Not Sent", update_modified=False)
        assert not runner.reconcile(key)["ok"]
        rejected(runner.activate, key)
        frappe.db.set_value("Email Queue Recipient", recipient, "status", "Sent", update_modified=False)
        runner.activate(key)
        frappe.db.set_value("Email Queue", direct.name, "message", "changed", update_modified=False)
        rejected(runner.reverse_delta, key)
        frappe.db.set_value("Email Queue", direct.name, "message", direct.message, update_modified=False)
        sent = queue(key + "-new", "HD Ticket", ticket, key)
        rejected(runner.rollback, key)
        frappe.db.set_value("Email Queue", sent.name, "status", "Sending", update_modified=False)
        rejected(runner.reverse_delta, key)
        frappe.db.set_value("Email Queue", sent.name, "status", "Sent", update_modified=False)
        runner.reverse_delta(key)
        runner.rollback(key)
        restored = frappe.get_doc("Email Queue", sent.name).as_dict()
        expected = sent.as_dict()
        expected.update(reference_doctype="Issue", reference_name=key)
        assert restored == expected
        for original in baseline:
            current = frappe.get_doc("Email Queue", original.name).as_dict()
            assert current == original
        assert build_manifest(project=key)["mail_queue"] == 3
        assert frappe.db.count("Email Queue", {"name": ["like", key + "%"]}) == 4
        assert frappe.db.get_value("Communication", key, "reference_doctype") == "Issue"
    finally:
        frappe.db.rollback()
    return True
