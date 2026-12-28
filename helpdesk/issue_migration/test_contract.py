import json
import unittest
from pathlib import Path
from .mapping import project_values, restore_values, shipped


class Contract(unittest.TestCase):
    def test_discovery(self):
        from tempfile import TemporaryDirectory
        from .discovery import source_entries, verify
        with TemporaryDirectory() as tmp:
            client = Path(tmp, "client.ts")
            client.write_text("fetch('/api/resource/Task')", encoding="utf8")
            scan = lambda: dict(source_entries("external", Path(tmp)))
            self.assertEqual(scan(), {})
            client.write_text("fetch('/api/resource/Issue')", encoding="utf8")
            found = scan()
            self.assertEqual(list(found), ["source/external/client.ts"])
            with self.assertRaisesRegex(ValueError, "unknown=1"):
                verify(found, {})
            key, version = next(iter(found.items()))
            approval = {key: dict(version=version, owner="ERP", route="F16")}
            self.assertEqual(verify(found, approval), 1)
            self.assertEqual(verify(found, {key: dict(approval[key], route="excluded:F03")}), 1)
            for bad in ("", "F99", "pending", "F03", "excluded:F16"):
                with self.assertRaises(ValueError):
                    verify(found, {key: dict(approval[key], route=bad)})
            client.write_text("fetch('/api/resource/Issue', {method:'POST'})", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "changed=1"):
                verify(scan(), approval)
            client.unlink()
            with self.assertRaisesRegex(ValueError, "missing=1"):
                verify(scan(), approval)

    def test_split_dependencies(self):
        from .split_graph import analyse
        parents = {str(i): str(i - 1) if i else None for i in range(5000)}
        self.assertEqual(analyse(parents, ["4999", "0", "500"]), (["0", "500", "4999"], {}))
        parents["0"] = "1"
        self.assertEqual(analyse(parents, ["4999", "0"])[1], {"0": "cycle", "4999": "blocked"})

    def test_legacy_key(self):
        from .rules import legacy_key
        for route in ("/app/issue/ISS-1", "/issues/ISS-1/", "/support-teaching/ISS-1/edit"):
            self.assertEqual(legacy_key(route), "ISS-1")
        self.assertEqual(legacy_key("/app/issue/ISS-Учебный 2-01"), "ISS-Учебный 2-01")
        for route in ("/app/issue", "/app/issue/new", "/issues/list", "/issues/", "/issues/../edit",
                      "/app/issue/ISS-1/file", "/api/resource/Issue/ISS-1", "/helpdesk/tickets/1"):
            self.assertIsNone(legacy_key(route))

    def test_deadlines(self):
        from datetime import datetime, date
        from .rules import overdue
        midnight = datetime(2026, 1, 1)
        self.assertFalse(overdue("Open", False, None, None, midnight))
        self.assertFalse(overdue("Open", False, midnight, midnight.date(), midnight))
        self.assertTrue(overdue("Open", False, datetime(2025, 12, 31, 23, 59), date(2026, 1, 2), midnight))
        self.assertTrue(overdue("Open", False, None, date(2025, 12, 31), midnight))
        self.assertTrue(overdue("On Hold", True, None, None, midnight))
        for status in ("Closed", "Resolved"):
            self.assertFalse(overdue(status, True, None, date(2025, 1, 1), midnight))

    def test_route_validation(self):
        from .rules import target_path
        self.assertEqual(target_path("123", True), "/helpdesk/tickets/123")
        self.assertEqual(target_path("001", False), "/helpdesk/my-tickets/001")
        for key in ("../users", "a/b", "//external", None, "1?user=2"):
            self.assertIsNone(target_path(key, True))

    def test_default_sources(self):
        root = Path(__file__).with_name("shipped")
        for field, file in (("issue_type", "issue_type"), ("priority", "issue_priority"),
                            ("identification_type", "issue_identification_type")):
            rows = json.loads((root / (file + ".json")).read_text(encoding="utf-8"))
            self.assertCountEqual(shipped(field), rows)
            upstream = root.parents[3] / "dinext_projects/dinext_projects/fixtures" / (file + ".json")
            if upstream.is_file():
                self.assertCountEqual(rows, [r["name"] for r in json.loads(upstream.read_text(encoding="utf-8"))])
        self.assertEqual(set(shipped("status")), {"Open","Replied","On Hold","Resolved","Closed"})
        schema = root.parents[3] / "erpnext/erpnext/support/doctype/issue/issue.json"
        if schema.exists():
            fields = json.loads(schema.read_text(encoding="utf-8"))["fields"]
            status = next(field for field in fields if field["fieldname"] == "status")
            self.assertCountEqual(shipped("status"), status["options"].splitlines())

    def test_roundtrip(self):
        for kind in ("ЗНО", "ЗНИ", "Инцидент"):
            for priority in ("Низкий", "Средний", "Высокий"):
                for status in shipped("status"):
                    source = dict(issue_type=kind, priority=priority, status=status)
                    target, unknown = project_values(source)
                    self.assertFalse(unknown)
                    self.assertEqual(restore_values(target), source)
        self.assertEqual(target["ticket_type"], "Incident")
        self.assertEqual(target["priority"], "High")

    def test_site_values_stay_out(self):
        values = dict(issue_type="Local", priority="High", status="Off", identification_type="")
        target, unknown = project_values(values)
        self.assertFalse(target)
        self.assertEqual(unknown, values)
        self.assertNotIn("Local", shipped("issue_type"))
