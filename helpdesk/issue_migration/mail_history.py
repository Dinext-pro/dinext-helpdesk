"""Audit delivery records in place. Never invoke send, retry or queue insertion."""
import frappe


def collect(issue, links, ticket=None):
    communications = {item["row"]["name"] for item in links if item["doctype"] == "Communication"}
    communications.update(item["row"]["parent"] for item in links
                          if item["doctype"] == "Communication Link" and item["row"].get("parenttype") == "Communication")
    return _collect([issue] if issue else [], communications, ticket)


def inventory(keys):
    """Load mail in batches without fetching Issue and Communication bodies."""
    deliveries = {}
    for start in range(0, len(keys), 250):
        group = keys[start:start + 250]
        communications = set(frappe.get_all(
            "Communication", filters={"reference_doctype": "Issue", "reference_name": ["in", group]}, pluck="name"))
        communications.update(frappe.get_all(
            "Communication Link", filters={"link_doctype": "Issue", "link_name": ["in", group],
                                           "parenttype": "Communication"}, pluck="parent"))
        deliveries.update(_collect(group, communications, None))
    return deliveries


def _collect(issues, communications, ticket):
    from .runner import digest

    conditions = [{"reference_doctype": "Issue", "reference_name": ["in", issues]}] if issues else []
    if ticket:
        conditions.append({"reference_doctype": "HD Ticket", "reference_name": str(ticket)})
    if communications:
        conditions.extend([{"communication": ["in", sorted(communications)]},
                           {"reference_doctype": "Communication", "reference_name": ["in", sorted(communications)]}])
    records = {}
    for filters in conditions:
        for row in frappe.get_all("Email Queue", filters=filters, fields=["*"]):
            records[row.name] = row
    if not records:
        return {}
    recipients = {}
    for child in frappe.get_all("Email Queue Recipient", filters={"parent": ["in", list(records)]},
                                fields=["*"], order_by="parent, idx, name"):
        recipients.setdefault(child.parent, []).append(child)
    return {
        name: {"hash": digest([row, recipients.get(name, [])]), "status": row.status,
               "recipients": len(recipients.get(name, [])),
               "delivered": row.status == "Sent" and all(r.status == "Sent" for r in recipients.get(name, [])),
               "ticket_reference": bool(ticket and row.reference_doctype == "HD Ticket"
                                        and str(row.reference_name) == str(ticket))}
        for name, row in records.items()
    }


def require_drained(data):
    if any(not item["delivered"] for item in data.get("mail_queue", {}).values()):
        raise frappe.ValidationError("Reconcile unsettled email deliveries before switching the record")


def reverse(issue, ticket, baseline, data):
    require_drained(data)
    actual = data.get("mail_queue", {})
    if any(actual.get(name) != entry for name, entry in baseline.get("mail_queue", {}).items()):
        raise frappe.ValidationError("Historical email delivery changed")
    for name, row in actual.items():
        if not row["ticket_reference"]:
            continue
        current = frappe.db.get_value("Email Queue", name, ["reference_doctype", "reference_name", "status"],
                                      for_update=True)
        if not current or tuple(current) != ("HD Ticket", str(ticket), "Sent"):
            raise frappe.ValidationError("Concurrent delivery change")
        frappe.db.set_value("Email Queue", name, {"reference_doctype": "Issue", "reference_name": issue},
                            update_modified=False)
    if actual:
        data["mail_queue"] = collect(issue, data["links"], ticket)
