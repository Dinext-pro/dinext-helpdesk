"""Private localhost fixtures for the Cypress test. No web endpoints."""
import os
import re
from secrets import token_urlsafe

import frappe
from frappe.utils.password import remove_encrypted_password, update_password
from frappe.desk.doctype.notification_settings.notification_settings import create_notification_settings

from . import runner, test_site


PROJECT_FORM_READ = ("DocType", "Worker", "Risk Level", "Risk Probability", "Risk Impact")


def guard():
    runner.operator()
    if frappe.local.site != "localhost" or os.environ.get("DEV_SERVER") != "1":
        raise frappe.PermissionError


def users(key):
    return [f"{key.lower()}-{suffix}@example.invalid" for suffix in ("owner", "peer")]


def invalidate_permissions():
    # A Desk worker may repopulate the shared metadata while DocPerm is
    # uncommitted. Invalidate once more after the new rows are visible.
    for doctype in ("Issue", "Project", "Task", "Story Point", *PROJECT_FORM_READ):
        frappe.clear_cache(doctype=doctype)


def seed(with_history=False):
    guard()
    key = test_site.seed()
    password = token_urlsafe(24)
    owner, other = users(key)
    role = "Migration " + key
    frappe.get_doc(doctype="Role", name=role, role_name=role, desk_access=1).db_insert()
    if not frappe.db.exists("Custom DocPerm", {"parent": "Issue", "role": "Dinext_Issue_Creator",
                                               "if_owner": 1, "read": 1, "write": 0, "permlevel": 0}):
        raise frappe.ValidationError("Install the owner-only Dinext_Issue_Creator permission fixture")
    for email in (owner, other):
        doc = frappe.get_doc(doctype="User", name=email, email=email, first_name="Migration",
                             full_name="Migration", user_type="System User", enabled=1,
                             send_welcome_email=0, language="en")
        doc.db_insert()
        frappe.get_doc(doctype="Has Role", parent=email, parenttype="User",
                       parentfield="roles", role=role).db_insert()
        frappe.get_doc(doctype="Has Role", parent=email, parenttype="User",
                       parentfield="roles", role="Dinext_Issue_Creator").db_insert()
        frappe.get_doc(doctype="Has Role", parent=email, parenttype="User",
                       parentfield="roles", role="HD Customer").db_insert()
        update_password(email, password)
        create_notification_settings(email)
        frappe.db.set_value("Notification Settings", email, "enable_email_notifications", 0)
        frappe.clear_cache(user=email)
    grant_project(key)
    frappe.db.set_value("Issue", key, {"owner": owner, "raised_by": owner})
    if with_history:
        for suffix, direction, sender, recipient, body in (
            ("-sent", "Sent", "support@example.invalid", owner, "Support response"),
            ("-reply", "Received", owner, "support@example.invalid", "Customer follow-up"),
        ):
            frappe.get_doc(doctype="Communication", name=key + suffix, reference_doctype="Issue",
                           reference_name=key, communication_medium="Email", communication_type="Communication",
                           sent_or_received=direction, sender=sender, recipients=recipient, subject=key,
                           bcc="hidden-" + owner if suffix == "-sent" else None,
                           message_id=key + suffix + "@example.invalid", content=f"<p>{body} {key}</p>",
                           in_reply_to=key + "-sent" if suffix == "-reply" else None).db_insert()
    ticket = runner.apply(key)
    if with_history:
        runner.move_links(key)
    runner.activate(key)
    if not runner.reconcile(key)["ok"]:
        raise frappe.ValidationError("Seed reconciliation failed")
    frappe.db.after_commit.add(invalidate_permissions)
    return dict(key=key, owner=owner, other=other, password=password, ticket=ticket)


def seed_feedback_ticket():
    guard()
    if not frappe.conf.mute_emails:
        raise frappe.PermissionError
    data = seed(with_history=True)
    frappe.db.set_value(
        "HD Ticket", data["ticket"], "resolution_details", "Synthetic support resolution",
        update_modified=False,
    )
    return data


def grant_feedback_write(key):
    guard()
    owner, _ = users(key)
    role = "Migration " + key
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or frappe.db.get_value("Issue", key, "owner") != owner:
        raise frappe.PermissionError
    frappe.get_doc(doctype="Custom DocPerm", parent="Issue", parenttype="DocType", parentfield="permissions",
                   role=role, read=1, write=1, if_owner=1, permlevel=0).db_insert()
    frappe.clear_cache(user=owner)
    frappe.db.after_commit.add(invalidate_permissions)
    return True


def reimport_feedback(key):
    guard()
    owner, _ = users(key)
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or frappe.db.get_value("Issue", key, "owner") != owner:
        raise frappe.PermissionError
    prior_ticket = frappe.db.get_value(runner.JOURNAL, {"source_id": key, "active": 1}, "ticket_id")
    runner.reverse_delta(key)
    runner.rollback(key)
    archive = frappe.parse_json(frappe.db.get_value("Version", {"ref_doctype": "Issue", "docname": key}, "data"))
    assert archive["dinext_helpdesk"]["ticket"] == prior_ticket
    frappe.db.delete("Version", {"ref_doctype": runner.TICKET, "docname": prior_ticket})
    ticket = runner.apply(key)
    runner.move_links(key)
    runner.activate(key)
    return {"ticket": ticket, "feedback": archive["dinext_helpdesk"]["feedback"]}


def set_language(key, language, peer=False):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or language not in ("ru", "en"):
        raise frappe.PermissionError
    owner, other = users(key)
    if frappe.db.get_value("Issue", key, "owner") != owner:
        raise frappe.PermissionError
    user = other if peer else owner
    frappe.db.set_value("User", user, "language", language)
    frappe.clear_cache(user=user)
    return True


def grant_project(key):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key):
        raise frappe.PermissionError
    owner, _ = users(key)
    if not frappe.db.exists("User", owner) or frappe.db.get_value("Issue", key, "project") != key:
        raise frappe.PermissionError
    # Desk joins Project.project_name for the Issue list. Limit the fixture role
    # to the one synthetic project owned by this user.
    role = "Migration " + key
    if not frappe.db.exists("Role", role):
        raise frappe.PermissionError
    frappe.db.set_value("Project", key, "owner", owner)
    table = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": "Project"}) else "DocPerm"
    if not frappe.db.exists(table, {"parent": "Project", "role": role}):
        frappe.get_doc(doctype=table, parent="Project", parenttype="DocType",
                       parentfield="permissions", role=role, read=1, if_owner=1, permlevel=0).db_insert()
        frappe.clear_cache(doctype="Project")
    if frappe.db.exists("Role", "Dinext_User"):
        if not frappe.db.exists("Has Role", {"parent": owner, "role": "Dinext_User"}):
            frappe.get_doc(doctype="Has Role", parent=owner, parenttype="User",
                           parentfield="roles", role="Dinext_User").db_insert()
        if not frappe.db.exists("Project Team Details", {"parent": key, "pt_participant": owner}):
            frappe.get_doc(doctype="Project Team Details", parent=key, parenttype="Project",
                           parentfield="custom_ts_details", pt_participant=owner).db_insert()
        frappe.clear_cache(user=owner)
    return True


def make_agent(key):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key):
        raise frappe.PermissionError
    owner, _ = users(key)
    if frappe.db.get_value("Issue", key, "owner") != owner or not frappe.db.exists("User", owner):
        raise frappe.PermissionError
    if not frappe.db.exists("Has Role", {"parent": owner, "role": "Agent"}):
        frappe.get_doc(doctype="Has Role", parent=owner, parenttype="User",
                       parentfield="roles", role="Agent").db_insert()
    if not frappe.db.exists("HD Agent", owner):
        frappe.get_doc(doctype="HD Agent", name=owner, user=owner,
                       agent_name=key, is_active=1).db_insert()
    frappe.clear_cache(user=owner)
    return True


def grant_settings_role(key, role):
    if role not in ("Agent", "Agent Manager", "System Manager"):
        raise frappe.PermissionError
    make_agent(key)
    owner, _ = users(key)
    if not frappe.db.exists("Has Role", {"parent": owner, "role": role}):
        frappe.get_doc(doctype="Has Role", parent=owner, parenttype="User",
                       parentfield="roles", role=role).db_insert()
    profile = {"share_doctype": "User", "share_name": owner, "user": owner}
    if not frappe.db.exists("DocShare", profile):
        frappe.get_doc(doctype="DocShare", read=1, **profile).db_insert()
    frappe.clear_cache(user=owner)
    return True


def seed_knowledge_base_categories(key, keep_source_article=False):
    guard()
    owner, _ = users(key)
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or frappe.db.get_value("Issue", key, "owner") != owner:
        raise frappe.PermissionError
    items = []
    for suffix in (" source", " destination"):
        title = key + suffix
        category = frappe.get_doc(doctype="HD Article Category", owner=owner, category_name=title)
        category.db_insert()
        article = frappe.get_doc(doctype="HD Article", owner=owner, author=owner, category=category.name,
                                 title=title, status="Draft", content="<p>Synthetic knowledge base entry</p>")
        article.db_insert()
        items.append({"category": category.name, "title": title, "article": article.name})
        if keep_source_article and suffix == " source":
            frappe.get_doc(
                doctype="HD Article", owner=owner, author=owner, category=category.name,
                title=key + " remaining", status="Draft", content="<p>Synthetic entry kept in the source</p>",
            ).db_insert()
    return {"source": items[0], "destination": items[1], "renamed": key + " archive"}


def seed_address_book(key):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key):
        raise frappe.PermissionError
    owner, _ = users(key)
    if frappe.db.get_value("Issue", key, "owner") != owner:
        raise frappe.PermissionError
    email = f"{key.lower()}-contact@example.invalid"
    contact = frappe.get_doc(
        doctype="Contact", name=key, first_name=key,
        full_name=key, email_id=email,
    )
    contact.append("email_ids", {"email_id": email, "is_primary": 1})
    contact.db_insert()
    contact.email_ids[0].db_insert()
    customer = frappe.get_doc(
        doctype="HD Customer", name=key, customer_name=key,
        customer_type="Company", primary_contact=key, email_id=email,
    )
    customer.append("contacts", {"contact_name": key})
    customer.db_insert()
    customer.contacts[0].db_insert()
    empty = frappe.get_doc(
        doctype="HD Customer", name=key + "-empty", customer_name=key + "-empty",
        customer_type="Company",
    )
    empty.db_insert()
    # db_insert sets document ownership from the current Bench user.
    for record in (contact, customer, empty):
        frappe.db.set_value(record.doctype, record.name, "owner", owner, update_modified=False)
    return {"customer": key, "contact": key, "empty": empty.name, "email": email}


def cleanup_address_book(key):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key):
        raise frappe.PermissionError
    owner, _ = users(key)
    email = f"{key.lower()}-contact@example.invalid"
    member = {"parent": key, "parenttype": "HD Customer", "contact_name": key}
    customer = {"name": key, "owner": owner, "primary_contact": key}
    contact = {"name": key, "owner": owner, "email_id": email}
    if frappe.db.exists("HD Customer", customer):
        frappe.db.delete("HD Customer Member", member)
        frappe.db.delete("HD Customer", customer)
    frappe.db.delete("HD Customer", {"name": key + "-empty", "owner": owner})
    if frappe.db.exists("Contact", contact):
        frappe.db.delete("Contact Email", {"parent": key, "parenttype": "Contact", "email_id": email})
        frappe.db.delete("Contact", contact)
    if (
        frappe.db.exists("HD Customer", {"name": ["in", [key, key + "-empty"]]})
        or frappe.db.exists("HD Customer Member", member)
        or frappe.db.exists("Contact", {"name": key, "email_id": email})
    ):
        raise frappe.ValidationError("The synthetic address book was not removed")
    return True


def restore_transition(key):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key):
        raise frappe.PermissionError
    if frappe.db.get_value("Issue", key, "project") != key:
        raise frappe.PermissionError
    runner.reverse_delta(key)
    runner.rollback(key)
    return True


def grant_task(key):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or frappe.db.get_value("Issue", key, "project") != key:
        raise frappe.PermissionError
    if frappe.db.exists("Notification", {"document_type": "Task", "enabled": 1}) or frappe.db.exists(
            "Assignment Rule", {"document_type": "Task", "disabled": 0}):
        raise frappe.ValidationError("Task notifications and assignments must be inactive for this fixture")
    table = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": "Task"}) else "DocPerm"
    frappe.get_doc(doctype=table, parent="Task", parenttype="DocType", parentfield="permissions",
                   role="Migration " + key, read=1, create=1, write=1, if_owner=1, permlevel=0).db_insert()
    frappe.clear_cache(doctype="Task")


def seed_task():
    guard()
    data = seed()
    key = data["key"]
    runner.rollback(key)
    frappe.db.set_value("Issue", key, "user_resolution_time", 360, update_modified=False)
    data["ticket"] = runner.apply(key)
    runner.activate(key)
    make_agent(key)
    grant_task(key)
    return data


def seed_without_hd_role():
    data = seed()
    key, owner = data["key"], data["owner"]
    runner.rollback(key)
    frappe.db.delete("Has Role", {"parent": owner, "parenttype": "User", "role": "HD Customer"})
    frappe.clear_cache(user=owner)
    if frappe.has_permission("HD Ticket", "read", user=owner):
        raise frappe.ValidationError("The browser owner must lack a general Helpdesk role")
    data["ticket"] = runner.apply(key)
    runner.activate(key)
    return data


def seed_timesheet():
    from .test_timesheets import setup
    data, _, _, _ = setup()
    key = data["key"]
    data["ticket"] = runner.apply(key)
    runner.move_links(key)
    runner.activate(key)
    data["sheet"] = key + "-now"
    return data


def seed_estimates():
    from .test_estimates import setup
    data = setup()
    # Field write access in Desk is granted through a role. Limit the role
    # to the synthetic user's own Issue and remove it in cleanup.
    frappe.get_doc(doctype="Custom DocPerm", parent="Issue", parenttype="DocType",
                   parentfield="permissions", role="Migration " + data["key"],
                   read=1, write=1, if_owner=1, permlevel=0).db_insert()
    frappe.clear_cache(doctype="Issue")
    table = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": "Story Point"}) else "DocPerm"
    frappe.get_doc(doctype=table, parent="Story Point", parenttype="DocType", parentfield="permissions",
                   role="Migration " + data["key"], read=1, permlevel=0).db_insert()
    return data


def seed_issue_details():
    from frappe.model.naming import set_new_name
    from .issue_details import roles
    from .mapping import shipped

    data = seed_estimates()
    key, owner = data["key"], data["owner"]
    runner.rollback(key)
    issue = frappe.get_doc("Issue", key)
    kind = shipped("identification_type")[0]
    identification = issue.append("identification", {"type": kind, "code": "initial"})
    participant = issue.append("participants", {"type": "User", "role": roles(issue)[0], "participant": owner})
    hidden = issue.append("participants", {"type": "User", "role": roles(issue)[0], "participant": data["other"]})
    for row in (identification, participant, hidden):
        set_new_name(row)
        row.db_insert()
    frappe.get_doc(doctype="DocShare", share_doctype="Issue Identification Type",
                   share_name=kind, user=owner, read=1).db_insert()
    frappe.get_doc(doctype="DocShare", share_doctype="User", share_name=owner, user=owner, read=1).db_insert()
    data.update(ticket=runner.apply(key), identification=str(identification.name), participant=str(participant.name),
                hidden_participant=str(hidden.name), identification_type=kind)
    runner.move_links(key)
    runner.activate(key)
    return data


def seed_workload():
    data = seed_estimates()
    key, owner = data["key"], data["owner"]
    start, end = "2030-01-06", "2030-01-08"
    frappe.db.set_value("Task", key, {
        "issue": None, "exp_start_date": start, "exp_end_date": end,
    }, update_modified=False)
    frappe.db.set_value("User", owner, "onboarding_status", frappe.as_json({
        "Dinext Workspace Orientation": {"is_complete": True},
    }), update_modified=False)
    frappe.get_doc(doctype="ToDo", name=key + "-workload", reference_type="Task",
                   reference_name=key, allocated_to=owner, owner=owner,
                   description=key, status="Open").db_insert()
    kind = "Project Workload Assignment"
    frappe.get_doc(doctype=kind, name=key, task=key, user=owner, owner=owner, user_full_name="Migration",
                   role=data["role"], task_dates=1, date_from=start, date_to=end,
                   workload="В рабочих часах", wl_value=2).db_insert()
    perms = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": kind}) else "DocPerm"
    frappe.get_doc(doctype=perms, parent=kind, parenttype="DocType", parentfield="permissions",
                   role="Migration " + data["key"], read=1, if_owner=1, permlevel=0).db_insert()
    frappe.db.after_commit.add(lambda: frappe.clear_document_cache("User", owner))
    frappe.db.after_commit.add(lambda: frappe.clear_cache(doctype=kind))
    return data


def seed_virtual_navigation():
    data = seed_workload()
    key, owner = data["key"], data["owner"]
    kind = "Holiday List"
    frappe.get_doc(doctype=kind, name=key, holiday_list_name=key,
                   from_date="2026-01-01", to_date="2030-12-31").db_insert()
    frappe.db.set_value(kind, key, "owner", owner, update_modified=False)
    perms = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": kind}) else "DocPerm"
    frappe.get_doc(doctype=perms, parent=kind, parenttype="DocType", parentfield="permissions",
                   role="Migration " + key, read=1, if_owner=1, permlevel=0).db_insert()
    frappe.db.after_commit.add(lambda: frappe.clear_cache(doctype=kind))
    return data


def estimate_plan(key):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key) or frappe.db.get_value("Issue", key, "project") != key:
        raise frappe.PermissionError
    names = frappe.get_all("Project Work Efforts", filters={"pwe_project": key, "pwe_task": key}, pluck="name")
    return [[[row.pwea_month, row.pwea_plan, row.pwea_expected]
             for row in frappe.get_doc("Project Work Efforts", name).pwe_amount] for name in names]


def cleanup(key):
    guard()
    if not re.fullmatch(r"HD-MIG-[0-9a-f]{12}", key):
        raise frappe.PermissionError
    if frappe.db.get_value("Issue", key, "project") != key:
        raise frappe.PermissionError
    test_ticket = frappe.db.get_value(runner.JOURNAL, {"source_id": key}, "ticket_id")
    owner, _ = users(key)
    estimates = frappe.db.exists("Issue Estimations", {"parent": key, "name": key})
    if not estimates:
        for task in frappe.get_all("Task", filters={"issue": key, "project": key, "owner": owner},
                                   fields=["name", "type", "subject"]):
            if task.type == "Issue" or task.subject not in (key + " follow-up", " follow-up" + key):
                frappe.throw("Unexpected task attached to the test project")
            frappe.delete_doc("Task", task.name, ignore_permissions=True, delete_permanently=True)
            frappe.db.delete("Version", {"ref_doctype": "Task", "docname": task.name})
    if frappe.db.exists(runner.JOURNAL, {"source_id": key, "active": 1}):
        runner.reverse_delta(key)
    runner.rollback(key)
    if test_ticket:
        frappe.db.delete("Version", {"ref_doctype": runner.TICKET, "docname": test_ticket})
    frappe.db.delete("Version", {"ref_doctype": "Issue", "docname": key})
    for suffix in ("-reply", "-sent"):
        frappe.db.delete("Communication", {"name": key + suffix, "reference_doctype": "Issue",
                                           "reference_name": key, "message_id": key + suffix + "@example.invalid"})
    if estimates:
        workload_todo = {"name": key + "-workload", "reference_type": "Task",
                         "reference_name": key, "allocated_to": owner}
        if frappe.db.exists("ToDo", workload_todo):
            frappe.db.delete("Project Workload Assignment", {"name": key, "task": key, "user": owner, "owner": owner})
            frappe.db.delete("ToDo", workload_todo)
        for name in frappe.get_all("Project Work Efforts", filters={"pwe_project": key, "pwe_task": key}, pluck="name"):
            frappe.db.delete("Project Work Efforts Amount", {"parent": name, "parenttype": "Project Work Efforts"})
            frappe.db.delete("Version", {"ref_doctype": "Project Work Efforts", "docname": name})
            frappe.db.delete("Project Work Efforts", {"name": name})
        frappe.db.delete("Holiday", {"parent": key, "parenttype": "Holiday List"})
        holiday_list = {"name": key, "owner": owner}
        if frappe.db.exists("Holiday List", holiday_list):
            frappe.db.delete("Holiday List", holiday_list)
            for table in ("Custom DocPerm", "DocPerm"):
                frappe.db.delete(table, {"parent": "Holiday List", "role": "Migration " + key})
            frappe.db.after_commit.add(lambda: frappe.clear_cache(doctype="Holiday List"))
        frappe.db.delete("Working Hours Table", {"parent": key, "parenttype": "Working Hours"})
        frappe.db.delete("DocShare", {"share_name": key, "user": owner, "share_doctype": ["in", ["Issue", "Task"]]})
        frappe.db.delete("Issue Estimations", {"parent": key, "parenttype": "Issue"})
        frappe.db.delete("Task", {"name": key, "project": key})
    if frappe.db.exists("Worker", {"name": key, "wuser": owner, "wtimesheet_template": key}):
        frappe.db.delete("User Timesheet Position", {"name": key + "-old", "user_timesheet": key + "-prev"})
        frappe.db.delete("User Timesheet", {"name": ["in", [key + "-prev", key + "-now"]], "timesheet_from": owner})
        frappe.db.delete("ToDo", {"name": key, "reference_type": "Issue", "reference_name": key})
        frappe.db.delete("Worker", {"name": key, "wuser": owner})
        for field in frappe.get_meta("Timesheet Template").get_table_fields():
            frappe.db.delete(field.options, {"parent": key, "parenttype": "Timesheet Template"})
        frappe.db.delete("Timesheet Template", {"name": key})
    frappe.db.delete("Project Team Details", {"parent": key, "parenttype": "Project"})
    for table in ("Issue Identification", "Issue Participants"):
        frappe.db.delete(table, {"parent": key, "parenttype": "Issue"})
    frappe.db.delete("Issue", {"name": key})
    frappe.db.delete("Project", {"name": key})
    category_names = [key, key + " source", key + " destination", key + " archive"]
    categories = frappe.get_all("HD Article Category", filters={"category_name": ["in", category_names], "owner": owner},
                                pluck="name")
    for category in categories:
        for article in frappe.get_all("HD Article", filters={"category": category, "owner": owner}, pluck="name"):
            frappe.db.delete("HD Article Feedback", {"article": article})
            frappe.db.delete("Version", {"ref_doctype": "HD Article", "docname": article})
            frappe.db.delete("HD Article", {"name": article, "category": category, "owner": owner})
        if not frappe.db.exists("HD Article", {"category": category}):
            frappe.db.delete("HD Article Category", {"name": category, "owner": owner})
    for email in users(key):
        frappe.db.delete("HD Agent", {"name": email, "user": email, "agent_name": key})
        if frappe.db.exists("DocType", "TP Telephony Agent"):
            frappe.db.delete("TP Telephony Agent", {"name": email})
        frappe.db.delete("HD View", {"dt": "HD Ticket", "user": email, "owner": email})
        frappe.db.delete("Has Role", {"parent": email, "parenttype": "User"})
        frappe.db.delete("Sessions", {"user": email})
        frappe.db.delete("DocShare", {"share_doctype": "User", "share_name": email, "user": email})
        frappe.db.delete("Comment", {"reference_doctype": "User", "reference_name": email, "comment_type": "Shared"})
        frappe.db.delete("DocShare", {"share_doctype": "Issue Identification Type", "user": email})
        for child in frappe.get_meta("Notification Settings").get_table_fields():
            frappe.db.delete(child.options, {"parent": email, "parenttype": "Notification Settings"})
        frappe.clear_document_cache("Notification Settings", email)
        frappe.db.delete("Notification Settings", {"name": email})
        remove_encrypted_password("User", email)
        frappe.db.delete("User", {"name": email})
        frappe.clear_cache(user=email)
    frappe.db.delete("Custom DocPerm", {"parent": "Issue", "role": "Migration " + key})
    for table in ("Custom DocPerm", "DocPerm"):
        frappe.db.delete(table, {"parent": "Project", "role": "Migration " + key})
        frappe.db.delete(table, {"parent": "Task", "role": "Migration " + key})
        frappe.db.delete(table, {"parent": "Project Workload Assignment", "role": "Migration " + key})
        frappe.db.delete(table, {"parent": ("in", ["Story Point", *PROJECT_FORM_READ]),
                                 "role": "Migration " + key})
    frappe.db.after_commit.add(lambda: frappe.clear_cache(doctype="Project Workload Assignment"))
    frappe.clear_cache(doctype="Task")
    frappe.clear_cache(doctype="Project")
    frappe.db.delete("Role", {"name": "Migration " + key})
    frappe.clear_cache(doctype="Issue")
    frappe.db.after_commit.add(invalidate_permissions)
    return True
