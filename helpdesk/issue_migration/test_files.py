"""Prove private file identity and reject byte-level drift in the migration window."""
from hashlib import sha256
from pathlib import Path

import frappe

from . import runner
from .test_site import seed


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    created = []
    try:
        key = seed()
        content = b"\x00\xffDinext\r\n" + key.encode()
        for kind in ("Comment", "Communication"):
            frappe.get_doc(doctype=kind, name=key, reference_doctype="Issue", reference_name=key,
                           content=key).db_insert()
        expected = {}
        for suffix, parent, private in (("-a.bin", "Issue", 1), ("-b.bin", "Issue", 0),
                                        ("-c.bin", "Comment", 1), ("-d.bin", "Communication", 1)):
            filename = key + suffix
            path = Path(frappe.get_site_path("private" if private else "public", "files", filename))
            with path.open("xb") as stream:
                created.append(path)
                stream.write(content)
            frappe.get_doc(doctype="File", name=filename, file_name=filename,
                           file_url=("/private" if private else "") + "/files/" + filename,
                           file_type="BIN", is_private=private,
                           file_size=len(content), attached_to_doctype=parent,
                           attached_to_name=key).db_insert()
            expected[filename] = (filename, len(content), "BIN", private, sha256(content).hexdigest())
        name = runner.apply(key)
        runner.move_links(key)
        files = [r["row"] for r in runner.references("HD Ticket", name) if r["doctype"] == "File"]
        assert len(files) == 2
        from .links import indirect_files
        indirect = indirect_files(frappe.get_doc("HD Ticket", name), runner.references("HD Ticket", name))
        assert {row.name: (row.file_name, row.file_size, row.file_type, row.is_private, row.bytes_sha256)
                for row in [*files, *indirect.values()]} == expected
        altered = bytes([content[0] ^ 1]) + content[1:]
        created[0].write_bytes(altered)
        assert not runner.reconcile(key)["ok"]
        try:
            runner.activate(key)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Corrupted file accepted")
        created[0].write_bytes(content)
        missing = created[1]
        missing.unlink()
        try:
            runner.activate(key)
        except frappe.ValidationError as exc:
            assert str(exc) == "An attachment is missing from site storage"
        else:
            raise AssertionError("Missing file accepted")
        assert not frappe.db.get_value(runner.JOURNAL, key, "active")
        missing.write_bytes(content)
        runner.activate(key)
        for path in created:
            path.write_bytes(altered)
            assert not runner.reconcile(key)["ok"]
            try:
                runner.reverse_delta(key)
            except frappe.ValidationError:
                pass
            else:
                raise AssertionError("Historical bytes silently replaced")
            path.write_bytes(content)
        assert runner.reconcile(key)["ok"]
        runner.rollback(key)
        assert all(frappe.db.get_value("File", p.name, "attached_to_doctype") == "Issue"
                   and p.read_bytes() == content for p in created[:2])
        for path, kind in zip(created[2:], ("Comment", "Communication")):
            assert path.read_bytes() == content
            assert frappe.db.get_value("File", path.name, "attached_to_doctype") == kind
            assert frappe.db.get_value(kind, key, "reference_doctype") == "Issue"
    finally:
        frappe.db.rollback()
        for path in created:
            path.unlink(missing_ok=True)
    return True
