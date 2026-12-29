"""Operator CLI. Each call owns one batch, committed by Bench on successful return."""
import re
from contextlib import contextmanager

import frappe

from . import runner
from .split_graph import analyse

RUN = "Dinext Issue Run"


class Busy(frappe.ValidationError):
    pass


def lock_site():
    runner.operator()
    # A stable row in this site's database, even on the very first import.
    dt = frappe.qb.DocType("DocType")
    try:
        row = (frappe.qb.from_(dt).select(dt.name).where(dt.name == runner.JOURNAL)
               .for_update(nowait=True).run())
    except frappe.QueryTimeoutError as exc:
        raise Busy("Another Issue transfer is running on this site") from exc
    if not row:
        raise frappe.ValidationError("Install the transfer journal first")


@contextmanager
def batch():
    lock_site()
    frappe.db.savepoint("issue_run_batch")
    try:
        yield
    except frappe.QueryDeadlockError:
        raise
    except Exception:
        frappe.db.rollback(save_point="issue_run_batch")
        raise


def validate(run_id, checkpoint=0, batch_size=50):
    if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", run_id):
        raise frappe.ValidationError("Invalid run identifier")
    if type(checkpoint) is not int or checkpoint < 0 or type(batch_size) is not int or not 1 <= batch_size <= 500:
        raise frappe.ValidationError("Invalid checkpoint or batch size")


def selection(keys):
    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k for k in keys):
        raise frappe.ValidationError("Expected Issue IDs")
    return sorted(set(keys))


def ordered(keys):
    parents = dict(frappe.get_all("Issue", filters={"name": ["in", keys]},
                                  fields=["name", "issue_split_from"], as_list=True))
    order, defects = analyse(parents, parents)
    if defects or sorted(order) != keys:
        raise frappe.ValidationError("Include all split parents and resolve missing or circular references")
    return order


def dry_run(run_id, keys):
    lock_site()
    validate(run_id)
    order = ordered(selection(keys))
    results = {key: runner.dry_run(key) for key in order}
    return dict(run_id=run_id, total=len(order), ready=all(row["ready"] for row in results.values()),
                fingerprint=runner.digest(results), rejected=[k for k in order if not results[k]["ready"]],
                omitted_links={key: row["omitted_links"] for key, row in results.items() if row["omitted_links"]})


def load(run_id):
    row = frappe.db.get_value(RUN, run_id, ["run_id", "phase", "checkpoint", "manifest"],
                              as_dict=True, for_update=True)
    if row:
        if row.run_id != run_id:
            raise frappe.ValidationError("Run identifier differs in case")
        row.manifest = frappe.parse_json(row.manifest)
    return row


def summary(row):
    count = len(row.manifest["targets"]) if row.phase == "rollback" else len(row.manifest["order"])
    return dict(run_id=row.run_id, phase=row.phase, checkpoint=row.checkpoint,
                complete=row.checkpoint == count, total=count, fingerprint=runner.digest(row.manifest))


def save(row):
    values = dict(phase=row.phase, checkpoint=row.checkpoint, manifest=runner.encode(row.manifest))
    if frappe.db.exists(RUN, row.run_id):
        frappe.db.set_value(RUN, row.run_id, values)
    else:
        frappe.get_doc(doctype=RUN, name=row.run_id, run_id=row.run_id, **values).db_insert()
    return summary(row)


def require_pair(row, key):
    expected = row.manifest["targets"][key]
    pair = frappe.db.get_value(runner.JOURNAL, key, ["ticket_id", "source_hash"], as_dict=True, for_update=True)
    if not pair or pair.ticket_id != expected["ticket"] or pair.source_hash != expected["source"]:
        raise frappe.ValidationError("The transfer no longer matches the checkpoint")


def capture_native():
    from .inventory import native_baseline
    current = native_baseline()
    if (current["channels"] or {}).get("missing"):
        raise frappe.ValidationError("Resolve missing channel conversations before continuing")
    return current


def compare_native(row, current):
    baseline = row.manifest.get("native")
    if not baseline:
        raise frappe.ValidationError("This run lacks a native Helpdesk baseline")
    changes = {}
    for group in ("tickets", "settings", "channels"):
        prior, now = baseline[group] or {}, current[group] or {}
        # Keep conversation changes identifiable without logging contact handles.
        if group == "channels":
            prior = dict(prior)
            now = dict(now)
            prior.update(prior.pop("conversations", {}))
            now.update(now.pop("conversations", {}))
        changes[group] = {key: [prior.get(key), now.get(key)] for key in sorted(set(prior) | set(now))
                          if key not in prior or key not in now or prior[key] != now[key]}
    changes["changed"] = any(changes.values())
    changes["fingerprint"] = runner.digest([row.run_id, row.phase, row.checkpoint, baseline, current])
    return changes


def verify_ownership(row):
    """A repeated checkpoint must still identify exactly the same pairs in both directions."""
    keys, targets = row.manifest["order"], row.manifest["targets"]
    count = len(targets) - (row.checkpoint if row.phase == "rollback" else 0)
    expected = {key: targets[key]["ticket"] for key in keys[:count]}
    tickets = list(expected.values())
    filters = [["name", "in", keys], ["source_id", "in", keys]]
    if tickets:
        filters.append(["ticket_id", "in", tickets])
    pairs = frappe.get_all(runner.JOURNAL, or_filters=filters, fields=["name", "source_id", "ticket_id"])
    if (len(pairs) != len(expected) or len(set(tickets)) != count
            or any(item.name != item.source_id or expected.get(item.source_id) != item.ticket_id for item in pairs)
            or (tickets and frappe.db.count(runner.TICKET, {"name": ["in", tickets]}) != count)):
        raise frappe.ValidationError("Conflicting or missing Issue and Helpdesk correspondence")


def verify_native(row):
    verify_ownership(row)
    if compare_native(row, capture_native())["changed"]:
        raise frappe.ValidationError("Review independent Helpdesk changes before continuing")


def native_changes(run_id):
    lock_site()
    validate(run_id)
    row = load(run_id)
    if not row:
        raise frappe.ValidationError("Unknown run")
    return compare_native(row, capture_native())


def accept_native(run_id, fingerprint, evidence):
    """Record only the exact operator-reviewed delta. Never write to a native document."""
    with batch():
        validate(run_id)
        row = load(run_id)
        if not row or not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 500:
            raise frappe.ValidationError("Expected a run and a review reference")
        if frappe.conf.get("dinext_issue_writer") != "freeze":
            raise frappe.ValidationError("Freeze transition writes before confirming independent work")
        verify_ownership(row)
        current = capture_native()
        changes = compare_native(row, current)
        if not changes["changed"] or changes["fingerprint"] != fingerprint:
            raise frappe.ValidationError("Reload the independent Helpdesk changes")
        # A native ticket reclassified as an import cannot be approved as an ordinary deletion.
        excluded = set(row.manifest["native"]["tickets"]) - current["tickets"].keys()
        if excluded and any(runner.digest(str(key)) in excluded for key in frappe.get_all(runner.TICKET, pluck="name")):
            raise frappe.ValidationError("Conflicting ownership of an independent Helpdesk ticket")
        row.manifest["native_events"].append(dict(at=str(frappe.utils.now_datetime()), user=frappe.session.user,
                                              phase=row.phase, checkpoint=row.checkpoint, evidence=evidence.strip(),
                                              changes=changes))
        row.manifest["native"] = current
        return save(row)


def apply(run_id, keys, phase="import", batch_size=50, checkpoint=0):
    with batch():
        validate(run_id, checkpoint, batch_size)
        keys = selection(keys)
        row = load(run_id)
        if not row:
            if phase != "import" or checkpoint:
                raise frappe.ValidationError("Start at import checkpoint zero")
            row = frappe._dict(run_id=run_id, phase=phase, checkpoint=0,
                               manifest=dict(order=ordered(keys), targets={}, native=capture_native(), native_events=[]))
            verify_ownership(row)
        else:
            verify_native(row)
        if sorted(row.manifest["order"]) != keys:
            raise frappe.ValidationError("Cannot change the source set of an existing run")
        if phase == "activate" and row.phase == "import" and summary(row)["complete"] and checkpoint == 0:
            row.phase, row.checkpoint = phase, 0
        if phase not in ("import", "activate") or row.phase != phase or checkpoint > row.checkpoint:
            raise frappe.ValidationError("Unexpected phase or checkpoint")
        if checkpoint < row.checkpoint or summary(row)["complete"]:
            return summary(row)
        portion = row.manifest["order"][checkpoint:checkpoint + batch_size]
        if phase == "import":
            if frappe.db.exists(runner.JOURNAL, {"source_id": ["in", portion]}):
                raise frappe.ValidationError("An Issue already belongs to another transfer")
            targets = runner.transfer(portion)
            for key, name in targets.items():
                row.manifest["targets"][key] = dict(ticket=name, source=frappe.db.get_value(
                    runner.JOURNAL, key, "source_hash"))
        else:
            for key in portion:
                require_pair(row, key)
                runner.move_links(key)
                runner.activate(key)
        row.checkpoint += len(portion)
        verify_native(row)
        return save(row)


def rollback(run_id, checkpoint, batch_size=50):
    with batch():
        validate(run_id, checkpoint, batch_size)
        row = load(run_id)
        if not row:
            raise frappe.ValidationError("Unknown run")
        verify_native(row)
        if (row.phase == "activate" or row.manifest.get("activated")) and frappe.conf.get("dinext_issue_writer") != "freeze":
            raise frappe.ValidationError("Freeze both writers before rolling back a routed batch")
        if row.phase != "rollback":
            row.manifest["activated"] = row.checkpoint if row.phase == "activate" else 0
            row.phase, row.checkpoint = "rollback", 0
        if checkpoint > row.checkpoint:
            raise frappe.ValidationError("Unexpected rollback checkpoint")
        if checkpoint < row.checkpoint or summary(row)["complete"]:
            return summary(row)
        keys = list(reversed(row.manifest["order"][:len(row.manifest["targets"])]))
        for key in keys[checkpoint:checkpoint + batch_size]:
            require_pair(row, key)
            if frappe.db.get_value(runner.JOURNAL, key, "active"):
                runner.reverse_delta(key)
                row.manifest["targets"][key]["returned"] = frappe.db.get_value(runner.JOURNAL, key, "source_hash")
            if not runner.reconcile(key)["ok"]:
                raise frappe.ValidationError("Reconcile ticket changes before rollback")
            runner.rollback(key)
            row.checkpoint += 1
        verify_native(row)
        return save(row)


def reconcile(run_id):
    lock_site()
    validate(run_id)
    row = load(run_id)
    if not row:
        raise frappe.ValidationError("Unknown run")
    verify_ownership(row)
    total = len(row.manifest["targets"])
    left = total - row.checkpoint if row.phase == "rollback" else total
    failed = []
    for index, key in enumerate(row.manifest["order"][:total]):
        if index < left:
            require_pair(row, key)
            active = frappe.db.get_value(runner.JOURNAL, key, "active")
            if ((row.phase != "rollback" and bool(active) != (row.phase == "activate" and index < row.checkpoint))
                    or not runner.reconcile(key)["ok"]):
                failed.append(key)
        else:
            expected = row.manifest["targets"][key]
            if (frappe.db.exists(runner.JOURNAL, key) or frappe.db.exists(runner.TICKET, expected["ticket"])
                    or runner.dry_run(key)["source_hash"] != expected.get("returned", expected["source"])):
                failed.append(key)
    changes = compare_native(row, capture_native())
    return dict(**summary(row), ok=not failed and not changes["changed"], failed=failed, native=changes)
