"""Issue split ancestry. IDs stay in the protected snapshot, reports use digests."""
from collections import Counter


def analyse(parents, keys):
    """Return parent-first order and per-record defects, without recursion limits."""
    requested = set(keys)
    done, order, defects = set(), [], {}
    for start in sorted(requested):
        path = {}
        current = start
        while current and current not in done:
            if current in path:
                cycle = list(path)[path[current]:]
                defects.update(dict.fromkeys(cycle, "self" if len(cycle) == 1 else "cycle"))
                break
            path[current] = len(path)
            parent = parents[current]
            if parent and parent not in parents:
                defects[current] = "missing"
                break
            current = parent
        for key in reversed(path):
            if parents[key] in defects:
                defects.setdefault(key, "blocked")
            done.add(key)
            if key in requested:
                order.append(key)
    return order, {key: defects[key] for key in order if key in defects}


def ancestry(parents):
    """Include upstream Issues outside a selected project without adding them to the import."""
    import frappe

    graph = dict(parents)
    pending = set(filter(None, parents.values())) - graph.keys()
    visited = set()
    while pending:
        visited.update(pending)
        rows = frappe.get_all("Issue", filters={"name": ["in", sorted(pending)]},
                              fields=["name", "issue_split_from"], as_list=True)
        graph.update(rows)
        pending = {parent for _, parent in rows if parent} - graph.keys() - visited
    return graph


def report(parents):
    from .runner import digest

    _, errors = analyse(ancestry(parents), parents)
    return dict(edges=sum(bool(v) for v in parents.values()), exceptions=dict(Counter(errors.values())),
                records={digest(k): {"reason": reason, "parent": digest(parents[k])}
                         for k, reason in errors.items()})


def require_parent(issue, pair):
    import frappe
    from .runner import JOURNAL, TICKET

    if not issue.issue_split_from:
        return
    parent = frappe.db.get_value(JOURNAL, {"source_id": issue.issue_split_from, "active": 1},
                                 "ticket_id", for_update=True)
    if (not parent or not frappe.db.exists(TICKET, parent)
            or str(frappe.db.get_value(TICKET, pair.ticket_id, "ticket_split_from")) != str(parent)):
        raise frappe.ValidationError("Activate and verify the split parent first")


def require_no_active_children(pair):
    import frappe
    from .runner import JOURNAL, TICKET

    children = frappe.get_all(TICKET, filters={"ticket_split_from": pair.ticket_id}, pluck="name")
    if children and frappe.db.exists(JOURNAL, {"active": 1, "ticket_id": ["in", list(map(str, children))]}):
        raise frappe.ValidationError("Disable split children first")
