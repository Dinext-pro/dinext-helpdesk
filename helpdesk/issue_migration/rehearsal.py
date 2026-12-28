"""Run only in a private restoration with outbound traffic and workers disabled."""
import time
from collections import Counter

import frappe

from . import runner
from .inventory import build_manifest


def require(condition, description):
    if not condition:
        raise frappe.ValidationError(description)


def counts():
    return {name: frappe.db.count(name) for name in (
        "Email Queue", "Communication", "Comment", "ToDo", "DocShare", "Task",
        "File", "Tag Link", "Notification Log", "Issue", "Customer")}


def run(with_delta=False):
    runner.operator()
    site = frappe.local.site
    if site != "rehearsal.invalid" or not (frappe.conf.pause_scheduler and frappe.conf.mute_emails):
        raise frappe.PermissionError
    started = time.monotonic()
    runner.prepare()
    keys = sorted(frappe.get_all("Issue", pluck="name"))
    require(keys and not frappe.db.count(runner.JOURNAL), "Expected an unused restoration")
    baseline, totals = build_manifest(), counts()
    independent_customers = {name: runner.digest(frappe.get_doc("HD Customer", name).as_dict())
                             for name in frappe.get_all("HD Customer", pluck="name")}
    runner.transfer(keys[:6], archive_unknown=True)
    frappe.db.commit()
    frappe.destroy()
    frappe.init(site=site)
    frappe.connect()
    frappe.set_user("Administrator")
    pairs = runner.transfer(keys, archive_unknown=True)
    require(len(set(pairs.values())) == len(keys), "Duplicate target")
    require(frappe.db.count("HD Ticket") == baseline["tickets"] + len(keys), "Ticket count")
    require(runner.transfer(keys, archive_unknown=True) == pairs, "Retry mismatch")
    moved, active, linked_customers = Counter(), [], 0
    for key, target in pairs.items():
        issue = frappe.get_doc("Issue", key)
        ticket = frappe.get_doc("HD Ticket", target)
        if issue.customer:
            require(ticket.customer and frappe.db.get_value("HD Customer", ticket.customer,
                                                            "erpnext_customer") == issue.customer,
                    "Invalid ERPNext customer reference")
            linked_customers += 1
        for field in ("subject", "description", "owner", "creation", "status", "raised_by"):
            require((issue.get(field) or "") == (ticket.get(field) or ""), field)
        if not runner.dry_run(key)["ready"]:
            continue
        runner.move_links(key)
        runner.activate(key)
        active.append(key)
        require(runner.destination(key) == "/helpdesk/tickets/" + target, "Agent route")
        moved.update(row["doctype"] for row in runner.references("HD Ticket", target))
    require(counts() == totals, "Unexpected side effect")
    frappe.db.commit()
    require(all(runner.reconcile(key)["ok"] for key in keys), "Reconciliation failed")
    if with_delta:
        key = active[-1]  # transfer orders parents first, reverse deltas start at a leaf
        subject = "Rehearsal " + frappe.generate_hash(length=12)
        frappe.db.set_value("HD Ticket", pairs[key], "subject", subject)
        note = frappe.get_doc(doctype="Comment", reference_doctype="HD Ticket",
                              reference_name=pairs[key], comment_type="Comment", content=subject)
        note.db_insert()
        frappe.db.commit()
        try:
            runner.revert(keys)
        except frappe.ValidationError:
            require(frappe.db.count(runner.JOURNAL) == len(keys), "Non-atomic revert")
        else:
            raise frappe.ValidationError("Overwrote accepted change")
        runner.reverse_delta(key)
        totals["Comment"] += 1
    runner.revert(keys)
    restored = build_manifest()
    require(independent_customers == {name: runner.digest(frappe.get_doc("HD Customer", name).as_dict())
                                     for name in frappe.get_all("HD Customer", pluck="name")},
            "Customer rollback mismatch")
    require(restored["target_fingerprint"] == baseline["target_fingerprint"], "Independent HD change")
    if with_delta:
        require(frappe.db.get_value("Issue", key, "subject") == subject, "Subject lost")
        require(frappe.db.get_value("Comment", note.name, "reference_name") == key, "Comment lost")
    else:
        require(baseline == restored, "Source drift")
    require(counts() == totals and not frappe.db.count(runner.JOURNAL), "Rollback mismatch")
    frappe.db.commit()
    return {"issues": len(keys), "active": len(active), "links": dict(moved), "delta": with_delta,
            "customer_links": linked_customers,
            "elapsed": round(time.monotonic() - started, 2)}
