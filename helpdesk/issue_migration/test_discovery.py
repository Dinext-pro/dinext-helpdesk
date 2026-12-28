"""T06. SQL-only fixtures, invisible outside this transaction."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import frappe

from . import discovery, runner


def run():
    runner.operator()
    if frappe.local.site != "localhost":
        raise frappe.PermissionError
    key = "HD-MIG-" + frappe.generate_hash(length=12)
    cases = {
        "Custom Field": dict(dt="Task", fieldname="custom_" + key, fieldtype="Link", options="Issue"),
        "Scheduled Job Type": dict(method="external.sync_issues", stopped=1, frequency="Daily"),
        "Email Template": dict(subject=key, response='<a href="/app/issue/{{ doc.name }}">Open</a>'),
    }
    try:
        before = dict(discovery.database_entries(tuple(cases)))
        approved = {k: dict(version=v, owner="synthetic", route="D18") for k, v in before.items()}
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "issue-review.json")
            with patch.object(discovery, "review_path", return_value=path), patch.object(
                discovery, "review", return_value=before
            ):
                assert discovery.export_review() == len(before) > 0
                assert path.stat().st_mode & 0o777 == 0o600
                try:
                    discovery.check()
                except ValueError as exc:
                    assert f"invalid={len(before)}" in str(exc)
                else:
                    raise AssertionError("Unreviewed draft accepted")
                path.write_text(json.dumps(approved), encoding="utf8")
                try:
                    discovery.export_review()
                except FileExistsError:
                    pass
                else:
                    raise AssertionError("Overwrote prior review")
                assert discovery.check() == len(before)
        for kind, fields in cases.items():
            doc = frappe.get_doc(doctype=kind, name=key, **fields)
            doc.db_insert()
            after = dict(discovery.database_entries(tuple(cases)))
            assert after.keys() - before.keys() == {f"db/{kind}/{key}"}
            try:
                discovery.verify(after, approved)
            except ValueError as exc:
                assert "unknown=1" in str(exc)
            else:
                raise AssertionError(kind)
            frappe.db.delete(kind, {"name": key})
        assert discovery.verify(dict(discovery.database_entries(tuple(cases))), approved) == len(before)
    finally:
        frappe.db.rollback()
    return True
