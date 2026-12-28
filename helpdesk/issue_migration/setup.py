"""Only migrate the exact shipped legacy permission rule."""

import json
from pathlib import Path

import frappe


def team_lead_rule():
    return json.loads(Path(__file__).with_name("shipped").joinpath("team_lead.json").read_text(encoding="utf-8"))


def install_team_lead_rule():
    kind = "DocType Permission Condition"
    if not frappe.db.exists("DocType", kind):
        return
    rules = frappe.get_all(kind, filters={"parent": "Issue_Permissions", "role": "Dinext_Team_Lead"},
                           fields=["name", "script"])
    if len(rules) != 1:
        return
    mapping = team_lead_rule()
    rule = rules[0]
    text = lambda value: (value or "").replace("\r\n", "\n").strip()
    if text(rule.script) == text(mapping["previous"]):
        frappe.db.set_value(kind, rule.name, "script", mapping["current"], update_modified=False)
        frappe.clear_cache(doctype="Issue")
