"""Issue web form entry points. Native HD tickets stay outside the transition."""
import re
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils.html_utils import sanitize_html

from .intake import INTAKE
from .mapping import project_values, shipped
from .runner import TICKET, digest, encode

ROUTES = ("issues", "support-teaching")
PILOT = "Dinext Helpdesk Portal Pilot"


def enabled():
    if frappe.session.user == "Guest":
        return False
    writer = frappe.conf.get("dinext_issue_writer")
    if writer:
        return writer == "helpdesk"
    # Explicit pilot enrolment only. Administrator implicitly has all roles.
    return PILOT in frappe.get_roles() and bool(frappe.db.exists("Has Role", {
        "parenttype": "User", "parent": frappe.session.user, "role": PILOT
    }))


def destination(path, args=None):
    path = path.removesuffix("/")
    for route in ROUTES:
        list_paths = (f"/{route}", f"/{route}/list")
        if route == "support-teaching":
            list_paths += (f"/{route}/new",)
        if path in list_paths and enabled():
            if not form_for(route).show_list:
                return
            params = {"dinext_form": route}
            if args and args.get("txt"):
                params["issue_search"] = args["txt"][:140]
            if args and args.get("status"):
                status, errors = project_values({"status": args["status"]})
                if errors:
                    frappe.throw(_("Unsupported Issue status filter."))
                params["filters"] = encode([["status", "=", status["status"]]])
            return "/helpdesk/my-tickets?" + urlencode(params)
        if route == "issues" and path == "/issues/new" and enabled():
            describe(route)
            return f"/helpdesk/my-tickets/new?dinext_form={route}"


def restored_form(path, args):
    """Return only scoped list and creation bookmarks after explicit rollback."""
    route = args.get("dinext_form")
    if (frappe.session.user == "Guest" or route not in ROUTES
            or frappe.conf.get("dinext_issue_writer") != "issue"):
        return
    if not frappe.db.exists("Web Form", {"route": route, "doc_type": "Issue", "published": 1}):
        return
    path = path.removesuffix("/")
    if path == "/helpdesk/my-tickets/new":
        return f"/{route}/new"
    if path == "/helpdesk/my-tickets":
        text = args.get("issue_search")
        return f"/{route}" + ("?" + urlencode({"txt": text[:140]}) if text else "")


def form_for(route):
    if not enabled() or route not in ROUTES:
        raise frappe.PermissionError
    form = frappe.get_doc("Web Form", {"route": route, "doc_type": "Issue", "published": 1})
    if (not form.login_required or form.anonymous or not form.allow_multiple or form.get("key_required")
            or form.apply_document_permissions or frappe.parse_json(form.condition_json or "[]")):
        raise frappe.PermissionError
    return form


@frappe.whitelist()
def describe(route: str):
    if route != "issues":
        raise frappe.PermissionError
    form = form_for(route)
    if not frappe.has_permission(TICKET, "create"):
        raise frappe.PermissionError
    options = form_options(form)
    if not options:
        frappe.throw(_("This form contains a default outside the approved Issue mapping."))
    from .internal import available
    options["services"] = available()
    return options


def form_options(form):
    defaults = {r.fieldname: r.default for r in form.web_form_fields}
    kind = defaults.get("issue_type") or ("ЗНО" if form.route == "issues" else None)
    priority = defaults.get("priority")
    if kind not in shipped("issue_type") or priority not in shipped("priority"):
        return None
    return dict(title=form.title, issue_type=kind, priority=priority, priorities=list(shipped("priority")))


@frappe.whitelist()
def list_data(route: str, text: str = "", filters: list | dict | str | None = None,
              order_by: str = "modified desc", page_length: int = 20, columns: list | str | None = None,
              rows: list | str | None = None, view: str | dict | None = None, is_default: bool = False,
              default_filters: list | dict | str | None = None):
    """Apply channel and search restrictions to both rows and the native count."""
    from helpdesk.api.doc import get_list_data
    from .runner import JOURNAL

    form = form_for(route)
    if not form.show_list or len(text) > 140:
        raise frappe.PermissionError
    from .access import require_guards
    require_guards()
    previous = frappe.flags.get("dinext_portal_list")
    try:
        frappe.flags.dinext_portal_list = (route, text.strip())
        result = get_list_data(
            doctype=TICKET, filters=filters or [], default_filters=default_filters or {},
            order_by=order_by, page_length=max(int(page_length), 1),
            columns=columns or [], rows=rows or [], view=view, is_default=is_default,
            show_customer_portal_fields=True,
        )
    finally:
        frappe.flags.dinext_portal_list = previous
    names = [str(row.name) for row in result["data"]]
    if names:
        source = dict(frappe.get_all(JOURNAL, filters={"ticket_id": ["in", names], "active": 1},
                                     fields=["ticket_id", "source_id"], as_list=True))
        for row in result["data"]:
            row["issue_key"] = source.get(str(row.name))
    result["portal_title"] = form.title
    result["can_create"] = bool(route == "issues" and form_options(form) and frappe.has_permission(TICKET, "create"))
    return result


def before_insert(doc, method=None):
    # The HD customer controller normally resets non-template fields. Only the
    # exact object constructed from our server-side mapping may retain these.
    if frappe.flags.get("dinext_portal_insert") is doc:
        doc.flags.ignore_permlevel_for_fields = [
            *(doc.flags.ignore_permlevel_for_fields or []), "priority", "ticket_type"
        ]


def uploads(names, user):
    result = []
    for name in sorted(names):
        if not frappe.db.get_value("File", {"name": name, "is_private": 1, "owner": user,
                                  "attached_to_doctype": ["is", "not set"],
                                  "attached_to_name": ["is", "not set"], "is_folder": 0},
                                  "name", for_update=True):
            raise frappe.PermissionError
        result.append(dict(name=name))
    return result


@frappe.whitelist(methods=["POST"])
def submit(route: str, subject: str, description: str, priority: str, request_id: str, attachments: list | str | None = None,
           service: str = ""):
    settings = describe(route)
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", request_id) or priority not in settings["priorities"]:
        raise frappe.ValidationError
    if not subject.strip() or len(subject) > 140 or len(description) > 30000:
        raise frappe.ValidationError
    files = frappe.parse_json(attachments) if attachments else []
    if not isinstance(files, list) or any(not isinstance(f, dict) or not isinstance(f.get("name"), str) for f in files):
        raise frappe.ValidationError
    names = [f["name"] for f in files]
    if names and not description.strip():
        frappe.throw(_("Please provide a description for the attachments."))
    if len(names) != len(set(names)):
        raise frappe.ValidationError
    user = frappe.session.user
    uid = digest(["portal", route, user, request_id])
    payload = digest([subject, description, priority, names] + ([service] if service else []))
    frappe.db.get_value("User", user, "name", for_update=True)
    prior = frappe.db.get_value(INTAKE, {"message_key": uid}, ["ticket_id", "archive", "issue"],
                                as_dict=True, for_update=True)
    if prior:
        if prior.issue or frappe.parse_json(prior.archive)["payload"] != payload:
            frappe.throw(_("This request identifier has already been used."))
        frappe.get_doc(TICKET, prior.ticket_id).check_permission("read")
        return {"name": prior.ticket_id}
    values, errors = project_values(dict(issue_type=settings["issue_type"], priority=priority))
    if errors:
        raise frappe.ValidationError
    ticket = frappe.new_doc(TICKET)
    if service:
        from .internal import applicant
        if service not in settings.get("services", []):
            raise frappe.PermissionError
        info = applicant(service)
        values["ticket_type"] = None
    ticket.update(values)
    ticket.update(dict(subject=subject.strip(), description=sanitize_html(description),
                       via_customer_portal=1, raised_by=user, attachments=uploads(names, user)))
    previous = frappe.flags.get("dinext_portal_insert")
    previous_internal = frappe.flags.get("dinext_internal_insert")
    if service:
        frappe.flags.dinext_internal_insert = ticket
    frappe.flags.dinext_portal_insert = ticket
    try:
        ticket.insert()
    finally:
        frappe.flags.dinext_portal_insert = previous
        frappe.flags.dinext_internal_insert = previous_internal
    ticket.reload()
    if (ticket.priority != values["priority"] or (ticket.ticket_type or None) != values["ticket_type"]
            or ticket.owner != user or ticket.raised_by != user):
        frappe.throw(_("Helpdesk did not preserve the portal request fields."))
    customer = frappe.db.get_value("HD Customer", ticket.customer, "erpnext_customer") if ticket.customer else None
    if ticket.customer and not customer:
        frappe.throw(_("Link the Helpdesk customer to ERPNext before accepting this request."))
    key = str(ticket.name)
    proof = dict(payload=payload, owner=user, created=str(ticket.creation), route=route)
    if service:
        if ticket.status != "Open":
            frappe.throw(frappe._("Internal requests require Open status"))
        proof["internal"] = info
    frappe.get_doc(doctype=INTAKE, name=key, ticket_id=key, channel=route, customer=customer,
                   message_key=uid, archive=encode(proof)).db_insert()
    if service:
        from .rotation import apply
        apply(ticket)
    return {"name": key}


def verify(entry, ticket):
    proof = frappe.parse_json(entry.archive)
    if (entry.channel not in ROUTES or proof["route"] != entry.channel or not ticket.via_customer_portal
            or proof["owner"] != ticket.owner or proof["created"] != str(ticket.creation)):
        frappe.throw(_("Cannot verify the original portal request."))
    return proof
