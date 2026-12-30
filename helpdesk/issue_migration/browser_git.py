"""Synthetic project ticket and GitLab mapping for Cypress on localhost."""

import re

import frappe
from frappe.utils.password import remove_encrypted_password, set_encrypted_password

from . import browser, browser_native_virtual
from .virtual_task import PROJECT_FIELD


def seed(port, secret, token):
    browser.guard()
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise frappe.ValidationError("Invalid fixture port")
    data = browser_native_virtual.seed(direct=True)
    key, owner, ticket = data["key"], data["owner"], data["native_ticket"]
    frappe.db.set_value("HD Ticket", ticket, {PROJECT_FIELD: key, "ticket_type": "Incident"})
    instance, mapping = key + "-git", key + "-mapping"
    project = "migration/" + key.lower()
    frappe.get_doc(doctype="GitLab Instance", name=instance, base_url=f"http://127.0.0.1:{port}",
                   enabled=1, verify_ssl=1, timeout_seconds=6).db_insert()
    set_encrypted_password("GitLab Instance", instance, token, "api_token")
    set_encrypted_password("GitLab Instance", instance, secret, "webhook_secret")
    set_encrypted_password("User", owner, token, "custom_gitlab_branch_api_token")
    frappe.get_doc(doctype="GitLab Project Mapping", name=mapping, parent=key, parenttype="Project",
                   parentfield="custom_git_project_mappings", gitlab_instance=instance, project=key,
                   gitlab_group_path="migration", gitlab_project_path=project, gitlab_project_id="99",
                   branch_naming_template="feature/{key}", default_base_branch="main",
                   enabled=1, is_default=1).db_insert()
    return dict(data, git_project=project, secret=secret)


def cleanup(key, ticket):
    browser.guard()
    owner, _ = browser.users(key)
    if (not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key)
            or not frappe.db.exists("HD Ticket", {"name": ticket, "raised_by": owner, PROJECT_FIELD: key})):
        raise frappe.PermissionError
    instance = key + "-git"
    artifacts = frappe.get_all("Development Artifact", filters={"gitlab_instance": instance}, pluck="name")
    if artifacts:
        frappe.db.delete("Development Artifact Link", {"artifact": ["in", artifacts]})
        frappe.db.delete("Development Artifact", {"name": ["in", artifacts]})
    frappe.db.delete("GitLab Event Log", {"gitlab_instance": instance})
    frappe.db.delete("GitLab Project Mapping", {"name": key + "-mapping", "parent": key})
    for field in ("api_token", "webhook_secret"):
        remove_encrypted_password("GitLab Instance", instance, field)
    remove_encrypted_password("User", owner, "custom_gitlab_branch_api_token")
    frappe.db.delete("GitLab Instance", {"name": instance})
    return browser_native_virtual.cleanup(key, direct=True, ticket_id=ticket)
