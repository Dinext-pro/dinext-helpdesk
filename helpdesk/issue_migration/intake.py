"""Scoped intake for new Helpdesk tickets. Independent Helpdesk inboxes stay native."""
from urllib.parse import quote
from html import escape

import frappe
from frappe.utils.html_utils import sanitize_html

from .inbound import addresses
from .links import indirect_files, move, references, refresh_indexes
from .mapping import project_values, restore_values
from .runner import COPY, TICKET, digest, encode, operator
from . import mail_history

INTAKE = "Dinext Helpdesk Intake"


def native_task_entry(*, ticket=None, task=None, lock=False):
    if (not (ticket or task) or not frappe.db.exists("DocType", INTAKE)
            or not frappe.db.has_column(INTAKE, "virtual_task")):
        return
    filters = {"issue": ["is", "not set"]}
    filters["ticket_id" if ticket else "virtual_task"] = str(ticket or task)
    return frappe.db.get_value(INTAKE, filters, ["name", "ticket_id", "project", "virtual_task", "archive"],
                               as_dict=True, for_update=lock)


def sync_virtual_task(ticket, project):
    if project and "dinext_project_tasks_gantt" in frappe.get_installed_apps():
        from .virtual_task import ticket_changed
        ticket_changed(frappe.get_doc(TICKET, ticket.name))


def managed(account):
    names = frappe.conf.get("dinext_issue_inboxes") or []
    return isinstance(names, (list, tuple)) and account.name in names


def paused(account):
    return managed(account) and frappe.conf.get("dinext_issue_writer") == "freeze"


def project_for(to, cc):
    recipients = addresses(to, cc)
    matches = [s for s in frappe.get_doc("Projects Email Mapping").setting_table
               if s.enabled and s.st_email and s.st_email.strip().casefold() in recipients]
    if not matches:
        return
    projects = {s.st_project for s in matches}
    if len(projects) != 1 or not all(projects):
        frappe.throw("Resolve the competing project routes before processing this email")
    project = frappe.get_doc("Project", projects.pop())
    if any(s.st_customer and s.st_customer != project.customer for s in matches):
        frappe.throw("The project and mailbox customer do not match")
    return project.name


def match_mail_subject(mail):
    """Retain the framework's subject fallback inside the routed inbox and project."""
    from frappe.utils.user import is_system_user

    inbox = mail.email_account.name
    project = project_for(mail.mail.get("To"), mail.mail.get("Cc"))
    reference = mail.get_reference_name_from_subject()
    subject = mail.clean_subject(mail.subject)
    filters = {"email_account": inbox, "subject": ("like", f"%{subject}%"),
               "creation": (">", mail.get_relative_dt(days=-60))}
    if not (len(subject) > 10 and is_system_user(mail.from_email)):
        filters["raised_by"] = mail.from_email

    def belongs_to_project(name):
        entry = native_task_entry(ticket=name)
        return not entry or entry.project == project

    if reference and frappe.db.exists(TICKET, {"name": reference, "email_account": inbox}):
        if belongs_to_project(reference):
            return frappe.get_doc(TICKET, reference)
    if subject:
        for name in frappe.get_all(TICKET, filters=filters, pluck="name", order_by="creation desc"):
            if belongs_to_project(name):
                return frappe.get_doc(TICKET, name)


def check_inbox(mail, existing):
    if not managed(mail.email_account):
        return existing
    if paused(mail.email_account):
        frappe.throw("Email intake is frozen")
    if frappe.conf.get("dinext_issue_writer") != "helpdesk":
        return existing
    mail.flags.dinext_managed_inbox = True
    if not mail.message_id:
        frappe.throw("Message-ID is required for the migration inbox")
    # Workers serialize just this inbox. Recheck using a locking read after waiting.
    if not frappe.db.get_value("Email Account", mail.email_account.name, "name", for_update=True):
        raise frappe.PermissionError
    item = frappe.db.get_value("Communication", {"email_account": mail.email_account.name,
                               "sent_or_received": "Received", "message_id": mail.message_id},
                               ["name", "sender"], as_dict=True, for_update=True)
    if item:
        if mail.from_email.casefold() not in addresses(item.sender):
            raise frappe.PermissionError
        return frappe.get_doc("Communication", item.name, for_update=True)
    return existing


def create_from_email(mail):
    if not managed(mail.email_account) or frappe.conf.get("dinext_issue_writer") != "helpdesk":
        return
    if mail.in_reply_to or mail.mail.get("References"):
        frappe.throw("Resolve the missing parent before accepting this reply")
    project = project_for(mail.mail.get("To"), mail.mail.get("Cc"))
    customer = frappe.db.get_value("Project", project, "customer") if project else None
    defaults, errors = project_values({"issue_type": "ЗНО", "priority": "Средний"})
    if errors:
        frappe.throw("Missing Issue defaults")
    uid = digest([mail.email_account.name, mail.message_id])
    if frappe.db.exists(INTAKE, {"message_key": uid}):
        frappe.throw("The original delivery must be reconciled before retrying")
    ticket = frappe.new_doc(TICKET)
    ticket.update(defaults)
    ticket.update(dict(subject=frappe.as_unicode(mail.subject)[:140], raised_by=mail.from_email,
                       email_account=mail.email_account.name))
    if customer:
        from .customers import resolve
        ticket.customer, _ = resolve(customer, None)
    # The native after_insert creates a second message when description is
    # supplied up front. The inbound parser owns the single full Communication.
    ticket.flags.ignore_mandatory = True
    ticket.insert(ignore_permissions=True)
    if not ticket.description and mail.content:
        text = sanitize_html(mail.content[:30000], linkify=True)
        if len(text) > 30000:
            plain = frappe.utils.strip_html(text)
            text = escape(plain[:30000], quote=False)
            if len(text) > 30000:
                text = escape(plain[:6000], quote=False)
        ticket.db_set("description", text, update_modified=False)
    frappe.get_doc(doctype=INTAKE, name=str(ticket.name), ticket_id=str(ticket.name), channel="Email",
                   email_account=mail.email_account.name, project=project, customer=customer, message_key=uid).db_insert()
    sync_virtual_task(ticket, project)
    return ticket.name


def reverse_new(ticket_id):
    """Only an explicitly registered transition ticket may receive a new ERPNext key."""
    operator()
    if frappe.conf.get("dinext_issue_writer") != "freeze":
        frappe.throw("Freeze intake before reverse migration")
    frappe.db.savepoint("reverse_new_ticket")
    try:
        return _return_ticket(ticket_id)
    except Exception:
        frappe.db.rollback(save_point="reverse_new_ticket")
        raise


def _return_ticket(ticket_id, *, parent_issue=None, plans=None):
    from frappe.model.delete_doc import check_if_doc_is_linked, check_if_doc_is_dynamically_linked
    from .receipts import require_drained
    from . import feedback
    from .runner import JOURNAL, record_reverse_history

    entry = frappe.get_doc(INTAKE, str(ticket_id), for_update=True)
    if entry.issue:
        if not frappe.db.exists("Issue", entry.issue) or frappe.db.exists(TICKET, entry.ticket_id):
            frappe.throw("Inconsistent reverse migration record")
        return entry.issue
    require_drained()
    if entry.ticket_id != str(ticket_id) or frappe.db.exists(JOURNAL, {"ticket_id": entry.ticket_id}):
        frappe.throw("Inconsistent ticket ownership")
    ticket = frappe.get_doc(TICKET, entry.ticket_id, for_update=True)
    from .split import evidence, inspect_children, restore_children
    state = frappe.parse_json(entry.archive or "{}")
    if plans is None:
        plans = inspect_children(ticket, state)
    if entry.channel == "Split" and not parent_issue:
        frappe.throw("Reverse the original ticket to restore the entire split tree")
    if entry.channel == "Email":
        descendants = [item["row"]["name"] for plan in plans for item in plan["links"]
                       if item["doctype"] == "Communication"]
        messages = frappe.get_all("Communication", filters={"email_account": entry.email_account,
                                  "sent_or_received": "Received", "reference_doctype": TICKET},
                                  or_filters=[["reference_name", "=", entry.ticket_id],
                                              ["name", "in", descendants]], pluck="message_id")
        if not any(digest([entry.email_account, mid]) == entry.message_key for mid in messages):
            frappe.throw("Cannot verify the original inbound message")
    elif entry.channel != "Split":
        from .portal import verify
        verify(entry, ticket)
    children = {str(n) for n in frappe.get_all(TICKET, filters={"ticket_split_from": entry.ticket_id}, pluck="name")}
    if (bool(ticket.ticket_split_from) != bool(parent_issue) or ticket.get("is_merged")
            or children != {plan["name"] for plan in plans}):
        frappe.throw("Resolve split or merged tickets before returning the new ticket")
    info = state.get("split", state).get("internal")
    if info:
        from .internal import FIELDS
        if (entry.channel not in ("issues", "Split") or ticket.ticket_type
                or set(info) != {"company", "issue_type", *FIELDS}
                or not all(frappe.get_meta("Issue").has_field(f) for f in FIELDS)):
            frappe.throw("Cannot restore internal service fields")
    keys = ("status", "priority") if info else ("status", "ticket_type", "priority")
    values = restore_values({k: ticket.get(k) for k in keys})
    if not all(values.values()):
        frappe.throw("Ticket values do not have a shipped Issue equivalent")
    customer = frappe.db.get_value("HD Customer", ticket.customer, "erpnext_customer") if ticket.customer else None
    if customer != (entry.customer or None) or (ticket.customer and not customer):
        frappe.throw("Resolve the customer link before reverse migration")
    records = references(TICKET, entry.ticket_id)
    history = mail_history.collect(None, records, entry.ticket_id)
    archive = {"ticket": ticket.as_dict(), "links": records, "mail_queue": history,
               "indirect_files": indirect_files(ticket, records),
               "versions": frappe.get_all("Version", filters={"ref_doctype": TICKET, "docname": entry.ticket_id},
                                           fields=["*"], order_by="creation, name")}
    if entry.channel == "Split":
        archive["split"] = state["split"]
    elif entry.channel != "Email":
        archive["portal"] = frappe.parse_json(entry.archive)
    if plans:
        archive["splits"] = state["splits"]
    mail_history.require_drained(archive)
    issue = frappe.new_doc("Issue")
    issue.update({k: ticket.get(k) for k in COPY})
    issue.update(values)
    if info:
        issue.update(info)
    if "portal" in archive:
        from .portal_edit import restore_description
        restore_description(issue, archive["portal"], evidence(archive, plans))
    issue.issue_split_from = parent_issue
    issue.update(dict(project=entry.project, customer=customer, sla_resolution_date=ticket.resolution_date,
                      sla_resolution_by=ticket.resolution_by))
    from .project import PLANNING, native_overdue
    planned = state.get("planning", {})
    if not set(planned) <= PLANNING:
        frappe.throw("Cannot restore unrecognized planning fields")
    issue.update(planned)
    if issue.meta.has_field("custom_is_overdue"):
        issue.custom_is_overdue = native_overdue(ticket, state, frappe.utils.now_datetime())
    issue.set_new_name()
    issue.db_insert()
    rating = feedback.values(ticket)
    receipts = feedback.detach_email_receipts(ticket)
    if receipts:
        archive["email_feedback_receipts"] = receipts
    record_reverse_history(
        issue.name, entry.ticket_id, rating=rating if any(rating.values()) else None, email_receipts=receipts,
    )
    if entry.get("virtual_task"):
        task = frappe.get_doc("Task", entry.virtual_task, for_update=True)
        if task.type != "Issue" or task.custom_linked_issue or task.project != entry.project:
            frappe.throw("Resolve the virtual task before reverse migration")
        frappe.db.set_value("Task", task.name, "custom_linked_issue", issue.name, update_modified=False)
        for child in frappe.get_all("Task", filters={"parent_task": task.name, "project": entry.project},
                                    fields=["name", "type", "issue"]):
            if child.type != "Issue" and not child.issue:
                frappe.db.set_value("Task", child.name, "issue", issue.name, update_modified=False)
        archive["virtual_task"] = task.name
        frappe.db.set_value(INTAKE, entry.name, "virtual_task", None, update_modified=False)
    if ticket.get("_liked_by"):
        frappe.db.set_value("Issue", issue.name, "_liked_by", ticket.get("_liked_by"), update_modified=False)
    if info and "assignment" in state:
        from .assignment import restore
        restore(issue, frappe._dict(assignment_state=encode(state["assignment"])))
        archive["assignment"] = state["assignment"]
    restore_children(plans, issue.name)
    mail_history.reverse(issue.name, entry.ticket_id, {}, dict(archive))
    from .git import restore_native_links
    restore_native_links(entry.ticket_id, issue.name)
    move(records, TICKET, entry.ticket_id, "Issue", issue.name)
    refresh_indexes("Issue", issue.name, records)
    if references(TICKET, entry.ticket_id):
        frappe.throw("A reference still points to this ticket")
    check_if_doc_is_linked(ticket)
    check_if_doc_is_dynamically_linked(ticket)
    frappe.db.set_value(INTAKE, entry.name, {"issue": issue.name, "archive": encode(archive)})
    frappe.db.delete(TICKET, {"name": entry.ticket_id})
    frappe.clear_document_cache(TICKET, entry.ticket_id)
    return issue.name


def restored_issue(path):
    if frappe.session.user == "Guest" or not frappe.db.exists("DocType", INTAKE):
        return
    for prefix in ("/helpdesk/tickets/", "/helpdesk/my-tickets/"):
        if path.startswith(prefix):
            key = path[len(prefix):].removesuffix("/")
            if not key.isascii() or not key.isdecimal() or frappe.db.exists(TICKET, key):
                return
            issue, channel = frappe.db.get_value(INTAKE, key, ["issue", "channel"]) or (None, None)
            if not issue or not frappe.db.exists("Issue", issue):
                return
            if prefix == "/helpdesk/my-tickets/":
                from .portal import ROUTES
                route = channel if channel in ROUTES else "issues"
                form = frappe.db.get_value("Web Form", {"route": route, "doc_type": "Issue", "published": 1})
                if form and frappe.get_doc("Web Form", form).has_web_form_permission("Issue", issue):
                    return f"/{route}/" + quote(issue, safe="")
                return
            if frappe.has_permission("Issue", "read", doc=issue):
                return "/app/issue/" + quote(issue, safe="")
