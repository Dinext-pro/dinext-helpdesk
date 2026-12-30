"""T34/T53: mail during the transition is registered once, then becomes a new Issue."""
from email.message import EmailMessage

import frappe

from . import browser, runner
from .test_site import seed


def run():
    browser.guard()
    from helpdesk.overrides.email_account import CustomInboundMail
    from .intake import project_for, reverse_new, INTAKE
    from .navigation import restored_issue

    flags = {k: frappe.flags.get(k) for k in ("initial_sync", "mute_emails", "in_test")}
    conf = {k: frappe.conf.get(k) for k in ("dinext_issue_writer", "dinext_issue_inboxes")}
    try:
        frappe.flags.update(initial_sync=True, mute_emails=True, in_test=True)
        key = seed()
        project = frappe.get_doc("Project", key)
        parent = frappe.get_doc(doctype="Task", name=key + "-parent", project=key,
                                subject=key, status="Open", is_group=1)
        parent.db_insert()
        setting = project.append("custom_issue_setting", {
            "issue_type": "ЗНО", "enable_virtual_task": 1, "parent_task": parent.name,
        })
        setting.db_insert()
        runner.prepare()
        addr = key.lower() + "@example.invalid"
        other = "cc-" + addr
        source = "user-" + addr
        account = frappe.get_doc(doctype="Email Account", name=key, email_id=addr, append_to="HD Ticket",
                                 enable_incoming=0, enable_outgoing=0, use_imap=0, enable_auto_reply=0)
        account.db_insert()
        for email, enabled in ((addr, 1), (other, 0)):
            frappe.get_doc(doctype="Setting Table", parent="Projects Email Mapping", parenttype="Projects Email Mapping",
                           parentfield="setting_table", enabled=enabled, st_email=email, st_project=key).db_insert()
        assert project_for("not-" + addr, other) is None
        assert project_for("User <" + source + ">", "Support <" + addr.upper() + ">") == key
        assert project_for(addr + ", " + source, addr) == key
        duplicate = frappe.get_doc(doctype="Setting Table", parent="Projects Email Mapping",
                                   parenttype="Projects Email Mapping", parentfield="setting_table",
                                   enabled=1, st_email=other, st_project=seed())
        duplicate.db_insert()
        try:
            project_for(addr, other)
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Competing recipients selected a project")
        frappe.db.delete("Setting Table", {"name": duplicate.name})
        message = EmailMessage()
        message["From"], message["To"], message["Cc"] = source, other, addr
        message["Message-ID"] = f"<{key}@example.invalid>"
        message["Subject"] = key
        message.set_content("<p>" + "x" * 31000 + "end-of-mail</p>", subtype="html")
        raw = message.as_bytes()

        def delivery():
            return CustomInboundMail(raw, account, uid=12)

        frappe.conf.dinext_issue_inboxes = [account.name]
        frappe.conf.dinext_issue_writer = "freeze"
        try:
            delivery().process()
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Mail was processed during freeze")
        count = frappe.db.count("HD Ticket")
        from .inventory import native_baseline
        from .project import context, set_expected_date
        independent = native_baseline()["tickets"]
        frappe.conf.dinext_issue_writer = "helpdesk"
        first = delivery().process()
        assert first.reference_doctype == "HD Ticket" and "end-of-mail" in first.content
        ticket = frappe.get_doc("HD Ticket", first.reference_name)
        assert ticket.ticket_type == "ЗНО" and ticket.priority == "Medium"
        assert len(ticket.description) <= 30000 and "x" * 29000 in ticket.description
        assert frappe.db.get_value(INTAKE, str(ticket.name), "project") == key
        assert context(ticket)["project"] == key
        task = frappe.db.get_value(INTAKE, str(ticket.name), "virtual_task")
        assert task
        assert frappe.db.get_value("Task", task, ["type", "project", "custom_linked_issue"]) == ("Issue", key, None)
        assert not frappe.db.exists("Issue", {"subject": ticket.subject, "raised_by": source})
        from dinext_project_tasks_gantt.virtual_task.helpers import mirror_target_for_issue_or_task as mirror
        from .navigation import virtual_task_destination
        assert mirror("Task", task) == ("HD Ticket", str(ticket.name))
        assert mirror("HD Ticket", str(ticket.name)) == ("Task", task)
        from .gantt import get_children
        rows = get_children(project=key, parent_task=parent.name)
        assert next(row["task_type_label"] for row in rows if row["id"] == task) == "ЗНО"
        assert virtual_task_destination(task) == "/helpdesk/tickets/" + str(ticket.name)
        assert context(ticket)["can_plan_workload"]
        expected = "2030-02-04"
        assert str(set_expected_date(str(ticket.name), expected, "")["expected"]) == expected
        assert str(frappe.db.get_value("Task", task, "exp_end_date")) == expected
        check_native_sync(ticket, task, setting)
        ticket.reload()
        old = ticket.status
        task_doc = frappe.get_doc("Task", task)
        task_doc.type = None
        try:
            task_doc.save()
        except frappe.ValidationError as exc:
            assert "virtual task cannot become an ordinary Task" in str(exc)
        else:
            raise AssertionError("Changing the type detached the native virtual Task")
        task_doc.reload()
        task_doc.priority = "High"
        task_doc.save()
        ticket.reload()
        assert ticket.status == old and ticket.priority == "High"
        ticket.priority = "Medium"
        ticket.save()
        assert frappe.db.get_value("Task", task, "priority") == "Medium"
        assert native_baseline()["tickets"] == independent
        assert delivery().process().name == first.name
        check_mail_routes(account, message, first.reference_name, other)
        assert frappe.db.count("HD Ticket") == count + 1
        assert frappe.db.get_value(INTAKE, str(ticket.name), "virtual_task") == task
        assert frappe.db.count("Communication", {"reference_name": str(ticket.name), "reference_doctype": "HD Ticket"}) == 1
        assert not frappe.db.exists("ToDo", {"reference_name": str(ticket.name), "reference_type": "HD Ticket"})
        from .test_inbound import incoming
        reply = incoming(account, key, source, first.message_id)
        second = reply.process()
        assert second.in_reply_to == first.name and str(second.reference_name) == str(ticket.name)
        from helpdesk.helpdesk.doctype.hd_ticket.api import split_ticket
        frappe.db.savepoint("split_mail")
        child = str(split_ticket(key + " follow-up", second.name))
        assert frappe.db.get_value("Communication", second.name, "reference_name") == child
        assert native_baseline()["tickets"] == independent
        frappe.conf.dinext_issue_writer = "freeze"
        original = reverse_new(str(ticket.name))
        follow_up = reverse_new(child)
        assert frappe.db.get_value("Issue", follow_up, "issue_split_from") == original
        assert frappe.db.get_value("Communication", second.name, "reference_name") == follow_up
        assert frappe.db.get_value("Communication", first.name, "reference_name") == original
        frappe.db.rollback(save_point="split_mail")
        frappe.conf.dinext_issue_writer = "helpdesk"
        try:
            incoming(account, key, " outsider@example.invalid", first.message_id, suffix="other").process()
        except frappe.PermissionError:
            pass
        else:
            raise AssertionError("A nonparticipant could append to the new ticket")
        child_task = frappe.get_doc(doctype="Task", name=key + "-child", project=key, subject=key,
                                  status="Open", parent_task=task)
        child_task.db_insert()
        ticket.reload()
        ticket.status = "Closed"
        ticket.resolution_details = "Accepted resolution"
        frappe.db.savepoint("open_child")
        try:
            ticket.save()
        except frappe.ValidationError as exc:
            assert "Complete the linked tasks" in str(exc)
        else:
            raise AssertionError("The new ticket closed while a child task was open")
        finally:
            frappe.db.rollback(save_point="open_child")
        frappe.conf.dinext_issue_writer = "freeze"
        first.reload()
        ticket.reload()
        try:
            set_expected_date(str(ticket.name), "2030-02-05", expected)
        except frappe.ValidationError as exc:
            assert "suspended" in str(exc)
        else:
            raise AssertionError("Planning accepted a change during freeze")
        assert str(frappe.db.get_value("Task", task, "exp_end_date")) == expected
        for doc in (ticket, first, frappe.new_doc("Issue")):
            try:
                doc.save(ignore_permissions=True)
            except frappe.ValidationError as exc:
                assert "suspended" in str(exc), str(exc)
                continue
            raise AssertionError(f"{doc.doctype} write allowed during freeze")
        dependent = frappe.get_doc(doctype="HD Email Feedback", name=key, ticket=ticket.name)
        dependent.db_insert()
        before = frappe.db.count("Issue")
        try:
            reverse_new(str(ticket.name))
        except frappe.LinkExistsError:
            assert frappe.db.count("Issue") == before
            assert frappe.db.get_value("Communication", first.name, "reference_doctype") == "HD Ticket"
            assert not frappe.db.get_value(INTAKE, str(ticket.name), "issue")
        else:
            raise AssertionError("Unmapped dependency was orphaned")
        frappe.db.delete("HD Email Feedback", {"name": key})
        frappe.db.set_value("HD Ticket", ticket.name, "_liked_by", runner.encode([source]), update_modified=False)
        feedback = {"feedback": None, "feedback_rating": 0.6, "feedback_extra": "Received help by email"}
        frappe.db.set_value("HD Ticket", ticket.name, feedback, update_modified=False)
        receipt = frappe.get_doc(doctype="HD Email Feedback", ticket=ticket.name, key=ticket.key,
                                 feedback_rating=feedback["feedback_rating"], feedback_extra=feedback["feedback_extra"])
        receipt.db_insert()
        development = prepare_git_rollback(key, str(ticket.name))
        issue = reverse_new(str(ticket.name))
        assert reverse_new(str(ticket.name)) == issue
        if development:
            check_git_rollback(issue, development)
        review = frappe.parse_json(frappe.db.get_value("Version", {"ref_doctype": "Issue", "docname": issue}, "data"))
        assert review["dinext_helpdesk"]["feedback"] == feedback
        assert review["dinext_helpdesk"]["email_feedback_receipts"] == [receipt.name]
        receipt.reload()
        assert not receipt.ticket and receipt.key == ticket.key
        assert receipt.feedback_rating == feedback["feedback_rating"] and receipt.feedback_extra == feedback["feedback_extra"]
        restored = frappe.get_doc("Issue", issue)
        assert restored.get("_liked_by") == runner.encode([source])
        assert restored.project == key and restored.issue_type == "ЗНО" and restored.priority == "Средний"
        assert str(restored.custom_expected_resolution_date) == expected
        assert not frappe.db.get_value(INTAKE, str(ticket.name), "virtual_task")
        assert frappe.db.get_value("Task", task, "custom_linked_issue") == issue
        assert frappe.db.get_value("Task", child_task.name, ["parent_task", "issue"]) == (task, issue)
        assert mirror("Task", task) == ("Issue", issue)
        assert restored.description == ticket.description and restored.subject == key
        assert frappe.db.get_value("Communication", first.name, ["reference_doctype", "reference_name"]) == ("Issue", issue)
        assert frappe.db.get_value("Communication", second.name, ["reference_name", "in_reply_to"]) == (issue, first.name)
        assert frappe.db.count("HD Ticket") == count
        assert restored_issue("/helpdesk/tickets/" + str(ticket.name)) == "/app/issue/" + issue
        assert not restored_issue("/helpdesk/tickets/0000")
        assert not restored_issue("/helpdesk/tickets/" + str(ticket.name) + "/edit")
    finally:
        frappe.flags.update(flags)
        frappe.conf.update(conf)
        frappe.db.rollback()
    return True


def check_mail_routes(account, message, original_ticket, other_recipient):
    from copy import deepcopy
    from helpdesk.overrides.email_account import CustomInboundMail
    from .intake import native_task_entry
    from .test_direct_virtual_task import expect_status_rejected

    frappe.db.savepoint("mail_same_subject")
    try:
        followup = deepcopy(message)
        followup.replace_header("Message-ID", "<same-route-" + message["Message-ID"][1:])
        same_route = CustomInboundMail(followup.as_bytes(), account, uid=13).process()
        assert str(same_route.reference_name) == str(original_ticket)
        other_project = seed()
        other_setting = frappe.get_doc("Project", other_project).append("custom_issue_setting", {
            "issue_type": "ЗНО", "enable_virtual_task": 1,
        })
        other_setting.db_insert()
        frappe.get_doc(doctype="Setting Table", parent="Projects Email Mapping", parenttype="Projects Email Mapping",
                       parentfield="setting_table", enabled=1, st_email=other_recipient,
                       st_project=other_project).db_insert()
        followup.replace_header("Message-ID", "<other-route-" + message["Message-ID"][1:])
        followup.replace_header("To", other_recipient)
        del followup["Cc"]
        raw = followup.as_bytes()
        other = CustomInboundMail(raw, account, uid=14).process()
        assert str(other.reference_name) != str(original_ticket)
        entry = native_task_entry(ticket=other.reference_name)
        assert entry.project == other_project and entry.virtual_task
        assert frappe.db.get_value("Task", entry.virtual_task, "project") == other_project
        assert CustomInboundMail(raw, account, uid=14).process().name == other.name
        followup.replace_header("Message-ID", "<other-reply-" + message["Message-ID"][1:])
        other_reply = CustomInboundMail(followup.as_bytes(), account, uid=15).process()
        assert str(other_reply.reference_name) == str(other.reference_name)
        assert frappe.db.count("Task", {"type": "Issue", "project": other_project}) == 1

        frappe.db.set_value(other_setting.doctype, other_setting.name, "enable_virtual_task", 0)
        followup.replace_header("Message-ID", "<project-only-" + message["Message-ID"][1:])
        followup.replace_header("Subject", f"{message['Subject']} project only")
        project_only = CustomInboundMail(followup.as_bytes(), account, uid=16).process()
        new_ticket = frappe.get_doc("HD Ticket", project_only.reference_name)
        entry = native_task_entry(ticket=new_ticket.name)
        assert entry.project == other_project and not entry.virtual_task
        assert frappe.db.count("Task", {"type": "Issue", "project": other_project}) == 1
        new_ticket.status = "Resolved"
        expect_status_rejected(new_ticket, "A resolution is required.")
        new_ticket.resolution_details = "Verified the request from email"
        new_ticket.save()
        frappe.db.set_value("Project", other_project, "is_active", "No")
        new_ticket.status = "Closed"
        expect_status_rejected(new_ticket, "The project is inactive.")
        assert new_ticket.status == "Open"
        frappe.db.set_value("Project", other_project, "is_active", "Yes")
        new_ticket.status = "Closed"
        new_ticket.save()
        assert new_ticket.reload().status == "Closed"
    finally:
        frappe.db.rollback(save_point="mail_same_subject")


def prepare_git_rollback(project, ticket):
    if "dinext_git" not in frappe.get_installed_apps():
        return
    from dinext_git.services.gitlab.helpdesk import ticket_key
    from dinext_git.services.gitlab.normalizer import normalize_pipeline_event
    from dinext_git.tests.test_utils import make_gitlab_instance

    instance = make_gitlab_instance()
    mapping = instance + "-rollback"
    frappe.get_doc(doctype="GitLab Project Mapping", name=mapping, parent=project, parenttype="Project",
                   parentfield="custom_git_project_mappings", gitlab_instance=instance, project=project,
                   gitlab_group_path="migration", gitlab_project_path="migration/" + instance.lower(),
                   gitlab_project_id="99", default_base_branch="main", enabled=1, is_default=1).db_insert()
    key = ticket_key(ticket)
    attributes = {"id": 12, "ref": "feature/" + key, "status": "success", "sha": "f" * 40}
    payload = {"object_attributes": attributes}
    artifact = normalize_pipeline_event(instance, mapping, payload)["pipeline"]
    link = frappe.db.get_value("Development Artifact Link", {
        "artifact": artifact, "target_doctype": "HD Ticket", "target_name": ticket, "extracted_key": key,
    }, "name")
    assert link
    return instance, mapping, key, payload, artifact, link


def check_git_rollback(issue, development):
    from dinext_git.services.gitlab.matcher import resolve_key
    from dinext_git.services.gitlab.normalizer import normalize_pipeline_event

    instance, mapping, key, payload, artifact, link = development
    assert resolve_key(key)["name"] == issue
    filters = {"artifact": artifact, "target_doctype": "Issue", "target_name": issue, "extracted_key": key}
    assert frappe.db.get_value("Development Artifact Link", filters, "name") == link
    assert normalize_pipeline_event(instance, mapping, payload)["pipeline"] == artifact
    assert frappe.db.count("Development Artifact Link", filters) == 1


def check_native_sync(ticket, task_name, setting):
    from .intake import native_task_entry
    from .project import context, set_expected_date, set_work_field

    frappe.db.savepoint("mail_task_sync")
    try:
        ticket.reload()
        task = frappe.get_doc("Task", task_name)
        parent = frappe.get_doc("Task", setting.parent_task)
        assert task.parent_task == parent.name
        assert [row.task for row in parent.depends_on].count(task.name) == 1
        assert task.description == ticket.description
        frappe.db.set_value(setting.doctype, setting.name, "enable_virtual_task", 0)
        ticket.update(dict(subject="Updated from ticket", status="On Hold", priority="Low", ticket_type="ЗНИ"))
        ticket.save()
        task.reload()
        assert (task.subject, task.status, task.priority, task.description) == (
            ticket.subject, "Cancelled", "Low", ticket.description,
        )
        task.update(dict(subject="Updated from task", status="Working", priority="High",
                         description="<p>Updated text from task</p>", exp_end_date="2030-02-07", custom_include=1))
        task.save()
        ticket.reload()
        assert (ticket.subject, ticket.status, ticket.priority, ticket.description) == (
            task.subject, "Replied", "High", task.description,
        )
        assert str(context(ticket)["expected"]) == "2030-02-07"
        assert context(ticket)["include"] == 1
        set_expected_date(str(ticket.name), "2030-02-08", "2030-02-07")
        assert str(frappe.db.get_value("Task", task.name, "exp_end_date")) == "2030-02-08"
        # With no ticket deadline, Gantt supplies the parent window as usual.
        frappe.db.set_value("Task", parent.name, "exp_end_date", "2030-02-13")
        set_expected_date(str(ticket.name), "", "2030-02-08")
        set_work_field(str(ticket.name), "custom_include", "0", "1")
        task.reload()
        assert not context(ticket)["expected"] and not task.custom_include
        assert str(task.exp_end_date) == "2030-02-13"
        if task.meta.has_field("story_point"):
            point = "Migration " + frappe.generate_hash(length=10)
            frappe.get_doc(doctype="Story Point", name=point, value=5, enabled=1).db_insert()
            set_work_field(str(ticket.name), "custom_story_point", point, "")
            task.reload()
            assert task.story_point == point
            task.story_point = None
            task.save()
            assert not context(ticket)["story_points"]
        task_count = frappe.db.count("Task", {"project": task.project, "type": "Issue"})
        assert task_count == 1
        assert native_task_entry(ticket=ticket.name).virtual_task == task.name
        assert native_task_entry(task=task.name).ticket_id == str(ticket.name)
        parent.reload()
        assert [row.task for row in parent.depends_on].count(task.name) == 1
    finally:
        frappe.db.rollback(save_point="mail_task_sync")
