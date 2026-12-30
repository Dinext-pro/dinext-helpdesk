"""Transactional operator operations. The caller owns the outer transaction."""
from hashlib import sha256
import json

import frappe

from . import feedback, mail_history
from .mapping import project_values, restore_values
from .links import PAIRS, references, move, refresh_indexes, indirect_files

JOURNAL = "Dinext Issue Transfer"
TICKET = "HD Ticket"
COPY = (
    "subject description raised_by contact email_account via_customer_portal "
    "resolution_details opening_date opening_time response_by resolution_time "
    "first_response_time first_responded_on avg_response_time user_resolution_time on_hold_since "
    "total_hold_time agreement_status service_level_agreement_creation owner creation modified_by modified _liked_by"
).split()
USER_INDEXES = ("_liked_by", "_seen")
TICKET_SOURCE_LINKS = {"contact": "Contact", "email_account": "Email Account"}


def encode(value):
    return json.dumps(value, default=str, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return sha256(encode(value).encode()).hexdigest()


def operator():
    if frappe.session.user != "Administrator" or getattr(frappe.local, "request", None):
        raise frappe.PermissionError


def prepare():
    """Create only the missing counterparts of shipped keys."""
    operator()
    for name, description in (("ЗНО", "Запрос на обслуживание"), ("ЗНИ", "Запрос на изменение")):
        if not frappe.db.exists("HD Ticket Type", name):
            frappe.get_doc(doctype="HD Ticket Type", name=name, description=description,
                           disabled=0).db_insert()
    if not frappe.db.exists("HD Ticket Status", "On Hold"):
        frappe.get_doc(doctype="HD Ticket Status", name="On Hold", label_agent="On Hold",
                       label_customer="On Hold", enabled=1, category="Paused", color="Orange").db_insert()
    if frappe.db.get_value("HD Ticket Status", "On Hold", "category") != "Paused":
        raise frappe.ValidationError("Incompatible On Hold status")


def transfer(keys, *, archive_unknown=False):
    """Single transaction batch. Lock sources in stable order before writing."""
    operator()
    if not isinstance(keys, list) or not keys or not all(isinstance(x, str) and x for x in keys):
        raise frappe.ValidationError("Expected Issue IDs")
    keys = sorted(set(keys))
    frappe.db.savepoint("issue_batch")
    try:
        parents = {}
        for key in keys:
            issue, _ = locked_pair(key)
            projection(issue, archive_unknown=archive_unknown)
            parents[key] = issue.issue_split_from
        from .split_graph import analyse, ancestry
        order, defects = analyse(ancestry(parents), keys)
        if defects and not archive_unknown:
            raise frappe.ValidationError("Broken Issue split graph: " + ", ".join(sorted(set(defects.values()))))
        result = {}
        for key in order:
            parent = parents[key]
            target = None
            if parent and key not in defects:
                target = result.get(parent) or frappe.db.get_value(JOURNAL, {"source_id": parent}, "ticket_id",
                                                                   for_update=True)
                if not target or not frappe.db.exists(TICKET, target):
                    if not archive_unknown:
                        raise frappe.ValidationError("Missing split parent")
                    target = None
            result[key] = _apply(key, target, archive_unknown=archive_unknown)
        for key in keys:
            if not reconcile(key)["ok"]:
                raise frappe.ValidationError("Batch mismatch")
        return result
    except frappe.QueryDeadlockError:
        raise
    except Exception:
        frappe.db.rollback(save_point="issue_batch")
        raise


def revert(keys):
    operator()
    frappe.db.savepoint("issue_revert")
    try:
        pending = set(keys)
        targets = {}
        for key in sorted(pending):
            _, pair = locked_pair(key)
            if pair:
                targets[key] = pair.ticket_id
        while pending:
            leaves = [key for key in sorted(pending) if key not in targets or
                      not frappe.db.exists(TICKET, {"ticket_split_from": targets[key]})]
            if not leaves:
                raise frappe.ValidationError("A split ticket still references this batch")
            for key in leaves:
                rollback(key)
                pending.remove(key)
    except frappe.QueryDeadlockError:
        raise
    except Exception:
        frappe.db.rollback(save_point="issue_revert")
        raise


def snapshot(issue, pair=None):
    links = references("Issue", issue.name)
    if pair:
        from .owner_access import bridge
        owner_share = bridge(pair)
        for item in references(TICKET, pair.ticket_id):
            if item["doctype"] == "DocShare" and item["row"]["name"] == owner_share:
                continue
            t, k = PAIRS[item["doctype"]]
            item["row"].update({t: "Issue", k: issue.name})
            links.append(item)
    links.sort(key=lambda item: (item["doctype"], item["row"]["name"]))
    result = {"source": issue.as_dict(), "links": links}
    result.update(feedback.snapshot(issue.name))
    deliveries = mail_history.collect(issue.name, links, pair.ticket_id if pair else None)
    if deliveries:
        result["mail_queue"] = deliveries
    files = indirect_files(issue, links)
    if files:
        result["indirect_files"] = files
    return result


def omitted_ticket_links(issue, pair):
    """Preserve the decision to leave obsolete source links in the archive."""
    retained = ()
    if pair:
        old_values = frappe.parse_json(pair.archive)["source"]
        state = frappe.parse_json(pair.assignment_state or "{}")
        retained = {field for field in state.get("omitted_links", ())
                    if issue.get(field) == old_values.get(field)}
    return [field for field, doctype in TICKET_SOURCE_LINKS.items()
            if issue.get(field) and (field in retained or not frappe.db.exists(doctype, issue.get(field)))]


def dry_run(key):
    operator()
    issue, pair = locked_pair(key)
    data = snapshot(issue, pair)
    omitted_links = omitted_ticket_links(issue, pair)
    errors = []
    try:
        projection(issue, omitted_links=omitted_links)
        from .customers import resolve
        resolve(issue.customer, pair, dry_run=True)
        if issue.issue_split_from:
            from .split_graph import report, require_parent
            defects = report({key: issue.issue_split_from})["exceptions"]
            if defects:
                raise frappe.ValidationError("Invalid split ancestry: " + ", ".join(defects))
            if pair:
                require_parent(issue, pair)
        mail_history.require_drained(data)
    except frappe.ValidationError as exc:
        errors.append(str(exc))
    return {"ready": not errors, "errors": errors, "source_hash": digest(data), "omitted_links": omitted_links,
            "references": len(data["links"]), "mail_queue": len(data.get("mail_queue", {}))}


def projection(issue, *, archive_unknown=False, omitted_links=()):
    result, exceptions = project_values({key: issue.get(key) for key in ("issue_type", "priority", "status")})
    from .internal import historical
    if "issue_type" in exceptions and historical(issue):
        exceptions.pop("issue_type")
        result["ticket_type"] = None
    for row in issue.get("identification") or []:
        _, invalid = project_values({"identification_type": row.type})
        exceptions.update(invalid)
    if archive_unknown:
        # Keep original keys only in the restricted journal, never substitute defaults.
        for field, target in (("priority", "priority"), ("issue_type", "ticket_type")):
            if field in exceptions:
                result[target] = None
                del exceptions[field]
        exceptions.pop("identification_type", None)
    for key, dt in (("ticket_type", "HD Ticket Type"), ("priority", "HD Ticket Priority"),
                    ("status", "HD Ticket Status")):
        if result.get(key) and not frappe.db.exists(dt, result[key]):
            exceptions["missing:" + dt] = result[key]
    if exceptions:
        raise frappe.ValidationError("Unmapped: " + ", ".join(sorted(exceptions)))
    result.update({field: issue.get(field) for field in COPY})
    result.update({field: None for field in TICKET_SOURCE_LINKS if field in omitted_links})
    result.update(resolution_date=issue.get("sla_resolution_date"),
                  resolution_by=issue.get("sla_resolution_by"),
                  status_category=frappe.db.get_value("HD Ticket Status", issue.status, "category"))
    return result


def locked_pair(key):
    from .runs import lock_site
    lock_site()
    issue = frappe.get_doc("Issue", key, for_update=True)
    pair = frappe.db.get_value(JOURNAL, {"source_id": key}, "*", as_dict=True, for_update=True)
    return issue, pair


def apply(key, *, archive_unknown=False):
    return transfer([key], archive_unknown=archive_unknown)[key]


def _apply(key, parent_ticket, *, archive_unknown):
    operator()
    from .access import require_guards
    require_guards()
    issue, pair = locked_pair(key)
    omitted_links = omitted_ticket_links(issue, pair)
    fields = projection(issue, archive_unknown=archive_unknown, omitted_links=omitted_links)
    fields["_seen"] = issue.get("_seen")
    fields["ticket_split_from"] = parent_ticket
    data = snapshot(issue, pair)
    fields.update(data.get("feedback", {}))
    mail_history.require_drained(data)
    from .customers import resolve
    fields["customer"], customer_hash = resolve(issue.customer, pair)
    source_hash = digest(data)
    if pair:
        ticket = frappe.get_doc(TICKET, pair.ticket_id, for_update=True)
        if digest(ticket.as_dict()) != pair.target_hash:
            raise frappe.ValidationError("Concurrent Helpdesk change")
        if (source_hash == pair.source_hash and str(ticket.ticket_split_from or "") == (parent_ticket or "")
                and all((ticket.get(field) or None) == (fields[field] or None)
                        for field in (*USER_INDEXES, *TICKET_SOURCE_LINKS))):
            return pair.ticket_id
        if pair.active:
            raise frappe.ValidationError("Cannot reimport changes into an active ticket")
        frappe.db.set_value(TICKET, pair.ticket_id, fields, update_modified=False)
    else:
        ticket = frappe.new_doc(TICKET)
        ticket.update(fields)
        ticket.generate_key()
        # Historical writes bypass HD notifications, SLA and assignment rules.
        ticket.db_insert()
        indexes = {field: fields[field] for field in USER_INDEXES if fields[field]}
        if indexes:
            frappe.db.set_value(TICKET, ticket.name, indexes, update_modified=False)
    feedback.restore_email_receipts(data.get("email_feedback_receipts", ()), ticket.name)
    saved = frappe.get_doc(TICKET, ticket.name)
    from .assignment import initial
    state = initial(issue)
    if omitted_links:
        state["omitted_links"] = omitted_links
    values = dict(source_id=key, ticket_id=str(ticket.name), source_hash=source_hash,
                  assignment_state=encode(state),
                  hd_customer=fields["customer"], created_customer_hash=customer_hash,
                  overdue=int(bool(issue.get("custom_is_overdue"))),
                  target_hash=digest(saved.as_dict()), archive=encode(data))
    if pair:
        frappe.db.set_value(JOURNAL, pair.name, values)
    else:
        frappe.get_doc(doctype=JOURNAL, **values).db_insert()
    return str(ticket.name)


def reconcile(key):
    operator()
    issue, pair = locked_pair(key)
    if not pair or not frappe.db.exists(TICKET, pair.ticket_id):
        return {"ok": False}
    saved = frappe.get_doc(TICKET, pair.ticket_id)
    actual = snapshot(issue, pair)
    return {"ok": digest(actual) == pair.source_hash == digest(json.loads(pair.archive))
            and all((issue.get(field) or None) == (saved.get(field) or None) for field in USER_INDEXES)
            and digest(saved.as_dict()) == pair.target_hash
            and feedback.email_receipts_linked(actual.get("email_feedback_receipts", ()), pair.ticket_id)}


def move_links(key):
    operator()
    issue, pair = locked_pair(key)
    if not pair or not reconcile(key)["ok"]:
        raise frappe.ValidationError("Reconcile before switching links")
    from .split_graph import require_parent
    require_parent(issue, pair)
    ticket = frappe.get_doc(TICKET, pair.ticket_id, for_update=True)
    if digest(ticket.as_dict()) != pair.target_hash:
        raise frappe.ValidationError("Concurrent Helpdesk change")
    records = json.loads(pair.archive)["links"]
    move(records, "Issue", key, TICKET, pair.ticket_id)
    refresh_indexes(TICKET, pair.ticket_id, records)
    saved = frappe.get_doc(TICKET, pair.ticket_id)
    state = frappe.parse_json(pair.assignment_state)
    from .access import original_shares
    state["shares"] = original_shares(records)
    state["indexes"] = {k: saved.get(k) for k in ("_assign", "_user_tags")}
    frappe.db.set_value(JOURNAL, pair.name, {"target_hash": digest(saved.as_dict()),
                                            "assignment_state": encode(state)})
    if not reconcile(key)["ok"]:
        raise frappe.ValidationError("Reference reconciliation failed")


def require_clean_projection(issue, pair):
    from .assignment import initial
    if pair.assignment_state:
        state = frappe.parse_json(pair.assignment_state)
        if (state.get("git_dirty") or state.get("planning") or state.get("estimate_edits")
                or state.get("portal_edits") or state.get("splits") or state.get("detail_edits")
                or any(state.get(k) != v for k, v in initial(issue).items())):
            raise frappe.ValidationError("Reverse project changes before disabling the ticket")


def rollback(key):
    operator()
    issue, pair = locked_pair(key)
    if not pair:
        return
    if pair.active:
        require_clean_projection(issue, pair)
    ticket = frappe.get_doc(TICKET, pair.ticket_id, for_update=True)
    if frappe.db.exists(TICKET, {"ticket_split_from": pair.ticket_id}):
        raise frappe.ValidationError("Roll back split children first")
    if digest(ticket.as_dict()) != pair.target_hash:
        raise frappe.ValidationError("Reverse delta required")
    previous = json.loads(pair.archive)
    actual = snapshot(frappe.get_doc("Issue", key), pair)
    if actual.get("mail_queue") != previous.get("mail_queue"):
        raise frappe.ValidationError("Reverse mail queue delta required")
    if digest(actual.get("indirect_files")) != digest(previous.get("indirect_files")):
        raise frappe.ValidationError("Indirect attachments changed")
    if digest(actual["links"]) != digest(previous["links"]):
        raise frappe.ValidationError("Reverse link delta required")
    receipts = feedback.detach_email_receipts(ticket, actual.get("email_feedback_receipts", ()))
    record_reverse_history(key, pair.ticket_id, email_receipts=receipts)
    move(previous["links"], TICKET, pair.ticket_id, "Issue", key)
    from .owner_access import revoke
    revoke(pair)
    frappe.db.delete(TICKET, {"name": pair.ticket_id})
    frappe.db.delete(JOURNAL, {"name": pair.name})
    from .customers import release
    release(pair)


def reverse_delta(key):
    """Accept reversible HD edits under freeze. Reject any unhandled target change."""
    operator()
    frappe.db.savepoint("issue_reverse_delta")
    try:
        return _reverse_delta(key)
    except frappe.QueryDeadlockError:
        raise
    except Exception:
        frappe.db.rollback(save_point="issue_reverse_delta")
        raise


def record_reverse_history(key, ticket, *, responses=None, portal_edits=None, rating=None, email_receipts=()):
    if not responses and not portal_edits and rating is None and not email_receipts:
        return
    audit = {"ticket": ticket, "responses": responses or {}, "portal_edits": portal_edits or []}
    if rating is not None:
        audit["feedback"] = rating
    if email_receipts:
        audit["email_feedback_receipts"] = email_receipts
    frappe.get_doc(
        doctype="Version", ref_doctype="Issue", docname=key,
        data=encode({"changed": [], "added": [], "removed": [], "row_changed": [], "dinext_helpdesk": audit}),
    ).db_insert()


def _reverse_delta(key):
    from .receipts import require_drained
    require_drained()
    issue, pair = locked_pair(key)
    if not pair or not pair.active:
        raise frappe.ValidationError("Inactive transfer")
    from .split_graph import require_no_active_children
    require_no_active_children(pair)
    baseline = json.loads(pair.archive)
    if digest(issue.as_dict()) != digest(baseline["source"]):
        raise frappe.ValidationError("Concurrent Issue edit")
    ticket = frappe.get_doc(TICKET, pair.ticket_id, for_update=True)
    current = ticket.as_dict()
    state = frappe.parse_json(pair.assignment_state) if pair.assignment_state else {}
    # The source matches the accepted snapshot. Rebuild its projection with
    # archived values omitted, then verify it against the original ticket hash.
    prior = projection(issue, archive_unknown=True, omitted_links=state.get("omitted_links", ()))
    updates = {}
    restored = current.copy()
    for field in (*COPY, "resolution_by", "resolution_date", "status", "status_category", "ticket_type", "priority"):
        if encode(current.get(field)) == encode(prior.get(field)):
            continue
        if field in ("owner", "creation"):
            raise frappe.ValidationError("Immutable identity changed")
        restored[field] = prior.get(field)
        if field == "_liked_by" and not prior.get(field):
            restored.pop(field)
        if field == "status_category":
            continue
        if field in ("status", "ticket_type", "priority"):
            updates.update(restore_values({field: current[field]}))
        else:
            original = {"resolution_by":"sla_resolution_by", "resolution_date":"sla_resolution_date"}.get(field, field)
            updates[original] = current.get(field)
    for field, original in state.get("indexes", {}).items():
        if field in restored:
            restored[field] = original
    from .split import evidence, inspect_children, restore_children
    plans = inspect_children(ticket, state)
    own = snapshot(issue, pair)
    data = evidence(own, plans)
    if plans:
        data["mail_queue"] = mail_history.collect(key, data["links"], pair.ticket_id)
    from .inbound import reverse_responses
    responses = reverse_responses(restored, baseline, data)
    feedback_delta = feedback.reverse(restored, baseline.get("feedback", {}))
    rating = {"feedback_rating": None} if restored.get("feedback_rating") == 0 else {}
    if restored.get("feedback_rating") is None:
        rating = {"feedback_rating": 0.0}
    index = {"idx": 0} if restored.get("idx") == 1 else {}
    # A regular Helpdesk save can fill these framework defaults. Accept only
    # a candidate whose complete state matches the original ticket hash.
    if not any(digest({**restored, **defaults}) == pair.target_hash
               for defaults in ({}, rating, index, rating | index)):
        raise frappe.ValidationError("Unmapped Helpdesk changes")
    # Frappe keeps this private field out of as_dict(), including when set.
    seen = ticket.get("_seen")
    if seen is not None and seen != issue.get("_seen"):
        updates["_seen"] = seen
    old_links = {(x["doctype"], x["row"]["name"]) for x in baseline["links"]}
    links = {(x["doctype"], x["row"]["name"]) for x in data["links"]}
    from .access import validate_share_delta
    validate_share_delta(baseline["links"], data["links"])
    from .links import removed_likes, removed_tag_links
    removed = removed_likes(issue, ticket, baseline["links"])
    removed.update(removed_tag_links(ticket, baseline["links"], state.get("indexes", {})))
    if any(kind != "DocShare" for kind, _ in old_links - links - removed):
        raise frappe.ValidationError("Missing historical links")
    for name, row in baseline.get("indirect_files", {}).items():
        if digest(data.get("indirect_files", {}).get(name)) != digest(row):
            raise frappe.ValidationError("Historical attachment changed")
    files = {x["row"]["name"]: x["row"]["bytes_sha256"] for x in data["links"] if x["doctype"] == "File"}
    for item in baseline["links"]:
        if item["doctype"] == "File" and files.get(item["row"]["name"]) != item["row"]["bytes_sha256"]:
            raise frappe.ValidationError("Historical file content changed")
    from .links import checked_indexes
    updates.update(checked_indexes(ticket, own["links"], state.get("indexes", {})))
    from .project import PLANNING
    planned = state.get("planning", {})
    if not set(planned) <= PLANNING:
        raise frappe.ValidationError("Invalid planning delta")
    updates.update(planned)
    from .portal_edit import restore_description
    restore_description(updates, state, data)
    mail_history.reverse(key, pair.ticket_id, baseline, data)
    if plans:
        restore_children(plans, key)
        data = snapshot(issue, pair)
    if state.get("git_dirty"):
        from dinext_git.services.gitlab.projector import collect_work_item_summary, summary_fields
        updates.update(summary_fields(collect_work_item_summary("Issue", key)))
    if updates:
        frappe.db.set_value("Issue", key, updates, update_modified=False)
    if issue.meta.has_field("custom_is_overdue"):
        frappe.db.set_value("Issue", key, "custom_is_overdue", pair.overdue, update_modified=False)
    from .assignment import restore
    restore(issue, pair)
    if state.get("estimate_edits"):
        from .estimates import overlay
        overlay(issue, state)
        issue.update_child_table("estimations")
    if state.get("detail_edits"):
        from .issue_details import restore as restore_details
        restore_details(issue, state)
        updates.update({table: None for table in state["detail_edits"]})
    record_reverse_history(key, pair.ticket_id, responses=responses, portal_edits=state.get("portal_edits"),
                           rating=feedback_delta)
    if feedback_delta is not None:
        data.update(feedback.snapshot(key))
    data["source"] = frappe.get_doc("Issue", key).as_dict()
    from .owner_access import revoke
    revoke(pair)
    from .assignment import initial
    frappe.db.set_value(JOURNAL, pair.name, dict(active=0, archive=encode(data),
                        assignment_state=encode(initial(frappe.get_doc("Issue", key))),
                        source_hash=digest(data), target_hash=digest(current)))
    return sorted(updates)


def resolve_legacy_issue(key):
    denied = frappe.PermissionError("Ticket unavailable")
    if frappe.session.user == "Guest" or not isinstance(key, str) or not key:
        raise denied
    target = frappe.db.get_value(JOURNAL, {"source_id": key}, "ticket_id")
    from .access import ticket_access
    if not target or not ticket_access(key, target, frappe.session.user):
        raise denied
    if not frappe.has_permission(TICKET, "read", doc=target):
        raise denied
    return target


def activate(key, *, archive_unknown=False):
    operator()
    from .access import require_guards
    from .receipts import require_cutover_handler

    require_guards()
    require_cutover_handler()
    issue, pair = locked_pair(key)
    projected = projection(issue, archive_unknown=archive_unknown)
    if archive_unknown:
        meta = frappe.get_meta(TICKET)
        for field in ("priority", "ticket_type"):
            df = meta.get_field(field)
            if not projected.get(field) and (df.reqd or df.mandatory_depends_on):
                raise frappe.ValidationError("Resolve required ticket values before activation")
    if not pair or not reconcile(key)["ok"]:
        raise frappe.ValidationError("Verify the ticket before routing")
    from .split_graph import require_parent
    require_parent(issue, pair)
    mail_history.require_drained(json.loads(pair.archive))
    if references("Issue", key):
        raise frappe.ValidationError("Move Issue references before activation")
    state = frappe.parse_json(pair.assignment_state) if pair.assignment_state else {}
    if "indexes" not in state:
        from .access import original_shares
        ticket = frappe.get_doc(TICKET, pair.ticket_id)
        state["shares"] = original_shares(json.loads(pair.archive)["links"])
        state["indexes"] = {k: ticket.get(k) for k in ("_assign", "_user_tags")}
        frappe.db.set_value(JOURNAL, pair.name, "assignment_state", encode(state))
    from .navigation import require_handler
    require_handler()
    frappe.db.set_value(JOURNAL, pair.name, "active", 1)
    if not pair.active:
        from .owner_access import grant
        if marker := grant(issue, pair):
            state["owner_bridge"] = marker
            frappe.db.set_value(JOURNAL, pair.name, "assignment_state", encode(state))
        from .git import adopt_deferred
        adopt_deferred(key)


def deactivate(key):
    operator()
    issue, pair = locked_pair(key)
    if pair and pair.active:
        from .split_graph import require_no_active_children
        require_no_active_children(pair)
        require_clean_projection(issue, pair)
        if not reconcile(key)["ok"]:
            raise frappe.ValidationError("Reverse Helpdesk changes before disabling the ticket")
        from .owner_access import revoke
        revoke(pair)
        state = frappe.parse_json(pair.assignment_state or "{}")
        state.pop("owner_bridge", None)
        frappe.db.set_value(JOURNAL, pair.name, "assignment_state", encode(state))
        frappe.db.set_value(JOURNAL, pair.name, "active", 0)


@frappe.whitelist()
def destination(key: str):
    """An inactive, missing or inaccessible pair never reveals a ticket number."""
    if not isinstance(key, str) or not key or not frappe.db.exists("DocType", JOURNAL):
        return None
    if not frappe.db.exists(JOURNAL, {"source_id": key, "active": 1}):
        return None
    try:
        target = resolve_legacy_issue(key)
    except (frappe.PermissionError, frappe.DoesNotExistError):
        return None
    from helpdesk.utils import is_agent
    from .rules import target_path
    return target_path(target, is_agent())
