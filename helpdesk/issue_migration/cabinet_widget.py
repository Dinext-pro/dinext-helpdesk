"""Deadlines for the viewer's assigned, readable tasks and issues."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, getdate

DUE_FIELDS = {"Task": "exp_end_date", "Issue": "sla_resolution_by"}


def document_statuses(doctype):
	field = frappe.get_meta(doctype).get_field("status")
	if not field or field.fieldtype != "Select" or not field.options:
		return ()
	return tuple(dict.fromkeys(value for line in field.options.splitlines() if (value := line.strip())))


def portal_access():
	if "dinext_portal" in frappe.get_installed_apps():
		from dinext_portal.integrations import item_limit, read, readable_fields
	else:
		from dinext_common.portal.access import readable_fields
		from dinext_common.portal.cabinets.data import item_limit, read
	return item_limit, read, readable_fields


def status_choices():
	readable_fields = portal_access()[2]

	choices = {}
	for doctype in DUE_FIELDS:
		if not frappe.has_permission(doctype, "read") or "status" not in readable_fields(doctype):
			continue
		for value in document_statuses(doctype):
			choices.setdefault(value, []).append(_(doctype))
	return [
		{"value": value, "label": escape_html(_(value)), "description": escape_html(" · ".join(sources))}
		for value, sources in choices.items()
	]


def summarize(rows, today, days, limit):
	end = add_days(today, days)
	counts = {"overdue": 0, "today": 0, "upcoming": 0}
	upcoming = []
	for item in rows:
		due = item["due"]
		if not due or due > end:
			continue
		bucket = "overdue" if due < today else "today" if due == today else "upcoming"
		counts[bucket] += 1
		upcoming.append({**item, "bucket": bucket})
	upcoming.sort(key=lambda item: (item["due"], item["label"], item["name"]))
	return {"items": upcoming[:limit], "counts": counts, "days": days}


def assigned_work(source, *, read, readable_fields, statuses=None):
	from dinext_projects.dashboard import LISTS

	selected = {value for value in statuses if isinstance(value, str)} if isinstance(statuses, list) else set()
	for definition in LISTS:
		doctype = definition["document_type"]
		if doctype not in DUE_FIELDS or source not in ("all", doctype):
			continue
		if not frappe.has_permission(doctype, "read"):
			continue
		field = DUE_FIELDS[doctype]
		required_fields = {"subject", field}
		if statuses:
			required_fields.add("status")
		if not required_fields.issubset(readable_fields(doctype)):
			continue
		filters = list(definition["list_filter"])
		if statuses:
			matching = [value for value in document_statuses(doctype) if value in selected]
			if not matching:
				continue
			filters = [entry for entry in filters if entry[1] != "status"]
			filters.append([doctype, "status", "in", matching])
		# Match Dinext's Assigned to Me scope. Never expose private ToDo content.
		assignments = frappe.get_all(
			"ToDo",
			fields=["reference_name", "date"],
			filters={"allocated_to": frappe.session.user, "reference_type": doctype, "status": "Open"},
			order_by="date desc",
		)
		dates = {row.reference_name: getdate(row.date) for row in assignments if row.date}
		assigned = {row.reference_name for row in assignments if row.reference_name}
		if doctype == "Issue":
			from .cabinet import deadlines as ticket_deadlines

			yield from ticket_deadlines(read, readable_fields, filters, assigned)
		names = sorted(assigned)
		if not names:
			continue
		filters.append([doctype, "name", "in", names])
		for row in read(doctype, ["name", "subject", field], filters):
			due = dates.get(row.name) or (getdate(row[field]) if row.get(field) else None)
			if due and frappe.has_permission(doctype, "read", doc=row.name):
				yield {"doctype": doctype, "name": row.name, "label": row.subject or row.name, "due": due}


def deadlines(workspace, options):
	from dinext_common.dinext_dashboard.providers.access import HubAccess
	from dinext_projects.dashboard import CARDS

	item_limit, read, readable_fields = portal_access()

	if frappe.session.user == "Guest" or not any(frappe.has_permission(dt, "read") for dt in DUE_FIELDS):
		return
	days = min(365, max(1, cint(options.get("days")) or 7))
	result = summarize(
		assigned_work(
			options.get("source") or "all",
			read=read,
			readable_fields=readable_fields,
			statuses=options.get("statuses"),
		),
		getdate(),
		days,
		item_limit(options, 3),
	)
	card = CARDS[0]
	if url := HubAccess().card_route(card["element_type"], card["target"]):
		result["link"] = {"label": _(card["label"]), "url": url}
	return result
