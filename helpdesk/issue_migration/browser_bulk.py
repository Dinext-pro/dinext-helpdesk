"""A guarded 20-ticket batch for the real Helpdesk worker and list UI."""
import re
from time import monotonic, sleep

import frappe
from frappe.utils.background_jobs import get_job

from . import browser, runner


def seed():
    browser.guard()
    if (not frappe.conf.mute_emails or frappe.conf.get("dinext_issue_writer")
            or frappe.db.exists("Notification", {"document_type": "HD Ticket", "enabled": 1})):
        raise frappe.PermissionError
    data = browser.seed()
    key, owner = data["key"], data["owner"]
    browser.make_agent(key)
    frappe.get_doc(doctype="Has Role", parent=data["other"], parenttype="User",
                  parentfield="roles", role="Agent").db_insert()
    frappe.clear_cache(user=data["other"])
    frappe.get_doc(doctype="Custom DocPerm", parent="Issue", parenttype="DocType",
                  parentfield="permissions", role="Migration " + key,
                  read=1, write=1, if_owner=1, permlevel=0).db_insert()
    names = [data["ticket"]]
    for index in range(1, 20):
        child = f"{key}-{index:02}"
        frappe.get_doc(doctype="Issue", name=child, project=key, subject=child,
                       issue_type="Инцидент", status="Open",
                       priority="Высокий", description=child,
                       resolution_details="Confirmed resolution" if index < 19 else "").db_insert()
        frappe.db.set_value("Issue", child, {"owner": owner, "raised_by": owner}, update_modified=False)
        ticket = runner.apply(child)
        runner.activate(child)
        names.append(ticket)
    frappe.clear_cache(doctype="Issue")
    return {**data, "names": names, "refused": [names[0], names[-1]]}


def sources(key):
    browser.guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or not frappe.db.exists("Issue", {"name": key, "project": key}):
        raise frappe.PermissionError
    expected = [key] + [f"{key}-{index:02}" for index in range(1, 20)]
    actual = frappe.get_all("Issue", filters={"project": key}, pluck="name")
    if set(actual) != set(expected):
        raise frappe.ValidationError("Unexpected bulk fixture Issues")
    return expected


def verify(key):
    keys = sources(key)
    for index, source in enumerate(keys):
        ticket = frappe.db.get_value(runner.JOURNAL, source, "ticket_id")
        status, resolved = frappe.db.get_value("HD Ticket", ticket, ["status", "resolution_date"])
        if index in (0, len(keys) - 1):
            assert status == "Open" and not resolved
        else:
            assert status == "Closed" and resolved
    return True


def cleanup(key, job_id=None):
    keys = sources(key)
    if job_id:
        job = get_job(job_id)
        if job:
            expected = {str(frappe.db.get_value(runner.JOURNAL, source, "ticket_id")) for source in keys}
            if (job.kwargs.get("user") != browser.users(key)[0]
                    or set(job.kwargs.get("kwargs", {}).get("docnames", [])) != expected):
                raise frappe.PermissionError
            deadline = monotonic() + 90
            while job.get_status() in ("queued", "started", "scheduled", "deferred"):
                if monotonic() >= deadline:
                    raise frappe.ValidationError("Synthetic bulk worker has not stopped")
                sleep(0.5)
    for source in reversed(keys):
        ticket = frappe.db.get_value(runner.JOURNAL, source, "ticket_id")
        runner.reverse_delta(source)
        runner.rollback(source)
        for doctype, name in (("Issue", source), ("HD Ticket", ticket)):
            frappe.db.delete("Version", {"ref_doctype": doctype, "docname": name})
            frappe.db.delete("Comment", {"reference_doctype": doctype, "reference_name": name})
        if source != key:
            frappe.db.delete("Issue", {"name": source, "project": key})
    return browser.cleanup(key)
