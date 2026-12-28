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
        project.append("custom_issue_setting", {"issue_type": "ЗНО", "enable_virtual_task": 1}).db_insert()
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
        from dinext_project_tasks_gantt.task_tree_gantt.get_data.attach import TaskRowAttach
        rows = [{"id": task, "task_type": "Issue"}]
        TaskRowAttach.type_labels(rows)
        assert rows[0]["task_type_label"] == "ЗНО"
        assert virtual_task_destination(task) == "/helpdesk/tickets/" + str(ticket.name)
        assert context(ticket)["can_plan_workload"]
        expected = "2030-02-04"
        assert str(set_expected_date(str(ticket.name), expected, "")["expected"]) == expected
        assert str(frappe.db.get_value("Task", task, "exp_end_date")) == expected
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
        issue = reverse_new(str(ticket.name))
        assert reverse_new(str(ticket.name)) == issue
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
