"""Adopt migration records and retire known prototype configuration."""

from hashlib import sha256
import json
from pathlib import Path

import frappe


PROTOTYPE_NAVIGATION = "Dinext Issue Helpdesk Navigation"
# The original Projects prototype's issue.js, with normalized line endings.
PROTOTYPE_NAVIGATION_HASH = "ab227d72ce2b89e3cf6add76233774a25b286ce581b1bf1dd1c245025db7afdd"


def adopt_prototype_journals():
    """Keep existing journal rows when their controllers move to Helpdesk."""
    for kind in ("Dinext Issue Transfer", "Dinext Issue Run", "Dinext Helpdesk Intake", "Dinext Mail Receipt"):
        if frappe.db.get_value("DocType", kind, "module") == "Dinext Projects":
            frappe.db.set_value("DocType", kind, "module", "Helpdesk", update_modified=False)
            frappe.clear_cache(doctype=kind)


def retire_prototype_navigation():
    conditions = {"name": PROTOTYPE_NAVIGATION, "dt": "Issue", "view": "Form", "enabled": 1}
    row = frappe.db.get_value("Client Script", conditions, ["name", "script"], as_dict=True, for_update=True)
    if not row or not row.script:
        return
    source = row.script.replace("\r\n", "\n").strip()
    if sha256(source.encode()).hexdigest() == PROTOTYPE_NAVIGATION_HASH:
        frappe.db.set_value("Client Script", row.name, "enabled", 0)
        frappe.clear_cache(doctype="Issue")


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
