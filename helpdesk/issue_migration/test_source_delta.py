"""Detect source changes across the final write freeze (T26)."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import frappe

from . import browser, inventory, runner
from .test_portal import denied
from .test_site import seed


def run():
    browser.guard()
    previous_writer = frappe.conf.get("dinext_issue_writer")
    attachment = None
    try:
        key = seed()
        variant, removed = seed(), seed()
        for name in (variant, removed):
            frappe.db.set_value("Issue", name, "project", key)
        issue = frappe.get_doc("Issue", key)
        identifier = issue.append("identification", {"type": "Synthetic", "code": "before"})
        identifier.db_insert()
        mail = frappe.get_doc(doctype="Communication", name=key, reference_doctype="Issue",
                              reference_name=key, content="before")
        mail.db_insert()
        todo = frappe.get_doc(doctype="ToDo", name=key, reference_type="Issue", reference_name=key,
                              allocated_to="Administrator", status="Open", description=key)
        todo.db_insert()
        tag = frappe.get_doc(doctype="Tag Link", name=key, document_type="Issue", document_name=key,
                             tag=key + "-before")
        tag.db_insert()
        filename = key + ".bin"
        path = Path(frappe.get_site_path("private", "files", filename))
        with path.open("xb") as stream:
            attachment = path
            stream.write(b"first")
        frappe.get_doc(doctype="File", name=filename, file_name=filename, file_size=5, is_private=1,
                       file_url="/private/files/" + filename, attached_to_doctype="Issue",
                       attached_to_name=key).db_insert()
        with TemporaryDirectory() as directory:
            manifest = Path(directory, "issue-source.json")
            with patch.object(inventory, "source_manifest_path", return_value=manifest):
                result = inventory.export_source_manifest(key, project=key)
                assert result["total"] == 3
                assert manifest.stat().st_mode & 0o777 == 0o600
                try:
                    inventory.export_source_manifest(key, project=key)
                except FileExistsError:
                    pass
                else:
                    raise AssertionError("Baseline overwritten")

                modified = frappe.db.get_value("Issue", key, "modified")
                mutations = (
                    (identifier.doctype, identifier.name, "code", "after"),
                    ("Communication", mail.name, "content", "after"),
                    ("ToDo", todo.name, "status", "Closed"),
                    ("Tag Link", tag.name, "tag", key + "-after"),
                )
                frappe.conf.dinext_issue_writer = "freeze"
                for doctype, name, field, value in mutations:
                    frappe.db.savepoint("source_delta")
                    frappe.db.set_value(doctype, name, field, value, update_modified=False)
                    assert inventory.source_delta(key)["changed"] == [key]
                    frappe.db.rollback(save_point="source_delta")
                attachment.write_bytes(b"other")
                assert inventory.source_delta(key)["changed"] == [key]
                for doctype, name, field, value in mutations:
                    frappe.db.set_value(doctype, name, field, value, update_modified=False)
                renamed = variant + "-renamed"
                frappe.conf.dinext_issue_writer = "issue"
                frappe.rename_doc("Issue", variant, renamed, rebuild_search=False, show_alert=False)
                frappe.db.delete("Issue", {"name": removed})
                new = seed()
                frappe.db.set_value("Issue", new, "project", key)
                assert frappe.db.get_value("Issue", key, "modified") == modified

                frappe.conf.dinext_issue_writer = "issue"
                denied(lambda: inventory.source_delta(key))
                frappe.conf.dinext_issue_writer = "freeze"
                delta = inventory.source_delta(key)
                assert delta["changed"] == [key]
                assert delta["added"] == sorted((new, renamed))
                assert delta["removed"] == sorted((removed, variant))
                assert delta["total"] == result["total"]
                assert delta["fingerprint"] != result["fingerprint"]
                assert inventory.source_delta(key) == delta
                assert not frappe.db.exists(runner.JOURNAL, key)

                saved = json.loads(manifest.read_text(encoding="utf8"))
                saved["baseline"]["issues"].pop(key)
                manifest.write_text(json.dumps(saved), encoding="utf8")
                denied(lambda: inventory.source_delta(key))
                manifest.write_text("{", encoding="utf8")
                denied(lambda: inventory.source_delta(key))
    finally:
        frappe.conf.dinext_issue_writer = previous_writer
        frappe.db.rollback()
        if attachment:
            attachment.unlink(missing_ok=True)
    return True
