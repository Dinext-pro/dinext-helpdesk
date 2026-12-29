"""Split historical mail, linked messages and private files; reverse without redelivery."""
from pathlib import Path

import frappe

from . import browser, runner
from .access import readable_tickets
from .intake import INTAKE, reverse_new
from .test_mail_history import queue
from .test_portal import denied


def prepare():
    data = browser.seed(with_history=True)
    key = data["key"]
    browser.make_agent(key)
    frappe.get_doc(doctype="Custom DocPerm", parent="Issue", parenttype="DocType",
                   role="Migration " + key, read=1, write=1, if_owner=1, permlevel=0).db_insert()
    frappe.clear_cache(doctype="Issue")
    return data


def run():
    browser.guard()
    from helpdesk.helpdesk.doctype.hd_ticket.api import split_ticket

    previous = frappe.conf.get("dinext_issue_writer")
    flags = {k: frappe.flags.get(k) for k in ("mute_emails", "initial_sync", "in_test")}
    paths = []
    try:
        frappe.flags.update(mute_emails=True, initial_sync=True, in_test=True)
        runner.prepare()
        data = prepare()
        key, owner, other = data["key"], data["owner"], data["other"]
        runner.rollback(key)
        anchor = key + "-reply"
        earlier = key + "-sent"
        for name, day in ((earlier, 1), (anchor, 2)):
            frappe.db.set_value("Communication", name, "communication_date", f"2026-01-0{day} 10:00:00")
        note = frappe.get_doc(doctype="Comment", name=key, reference_doctype="Issue", reference_name=key,
                              comment_type="Comment", content=key, creation="2026-01-03 09:00:00")
        note.db_insert()
        external = frappe.get_doc(doctype="Communication", name=key, reference_doctype="Project",
                                  reference_name=key, communication_type="Communication",
                                  communication_date="2026-01-04 09:00:00", content=key)
        external.db_insert()
        link = external.append("timeline_links", {"link_doctype": "Issue", "link_name": key})
        link.db_insert()
        queue(key, "Communication", anchor, anchor)
        for suffix, kind, parent in (("direct", "Issue", key), ("mail", "Communication", anchor)):
            filename = key + "-" + suffix + ".bin"
            path = Path(frappe.get_site_path("private", "files", filename))
            with path.open("xb") as stream:
                paths.append(path)
                stream.write(filename.encode())
            frappe.get_doc(doctype="File", name=filename, file_name=filename, is_private=1,
                           file_url="/private/files/" + filename, attached_to_doctype=kind,
                           attached_to_name=parent, owner=other).db_insert()
            frappe.db.set_value("File", filename, "owner", other)
        root = runner.apply(key)
        runner.move_links(key)
        runner.activate(key)
        before = frappe.db.count("Email Queue")
        count = frappe.db.count("HD Ticket")
        frappe.set_user(other)
        denied(lambda: split_ticket(key, anchor))
        frappe.set_user(owner)
        frappe.conf.dinext_issue_writer = "freeze"
        denied(lambda: split_ticket(key, anchor))
        frappe.conf.dinext_issue_writer = "helpdesk"
        denied(lambda: split_ticket(" ", anchor))
        denied(lambda: split_ticket(key + " first", earlier))
        assert frappe.db.count("HD Ticket") == count
        child = str(split_ticket(key + " split", anchor))
        assert str(split_ticket(key + " split", anchor)) == child
        denied(lambda: split_ticket(key + " conflict", anchor))
        assert frappe.db.count("HD Ticket") == count + 1
        assert frappe.db.count("Email Queue") == before
        assert frappe.db.get_value("Communication", earlier, "reference_name") == root
        assert frappe.db.get_value("Communication", anchor, "reference_name") == child
        assert frappe.db.get_value("Communication", key, "reference_name") == key
        assert frappe.db.get_value("Communication Link", link.name, "link_name") == child
        assert frappe.db.get_value("Comment", note.name, "reference_name") == child
        assert frappe.db.get_value("File", paths[0].name, "attached_to_name") == child
        assert frappe.db.get_value("File", paths[1].name, "attached_to_name") == anchor
        assert frappe.has_permission("HD Ticket", "read", doc=child)
        assert readable_tickets([frappe._dict(name=child)])
        assert frappe.get_list("HD Ticket", filters={"name": child})
        frappe.set_user("Administrator")
        from .test_inbound import incoming
        account = frappe.get_doc(doctype="Email Account", name=key, email_id=key.lower() + "@example.invalid",
                                 append_to="HD Ticket", enable_incoming=0, enable_outgoing=0)
        account.db_insert()

        def route(sender):
            mail = incoming(account, key, sender, anchor + "@example.invalid", suffix="new")
            mail.mail["References"] = f"<{earlier}@example.invalid> <{anchor}@example.invalid>"
            return mail.reference_document()

        assert str(route(owner).name) == child
        denied(lambda: route(other))
        frappe.db.set_value("HD Ticket", child, "raised_by", other, update_modified=False)
        frappe.set_user(other)
        assert not frappe.has_permission("HD Ticket", "read", doc=child)
        assert not readable_tickets([frappe._dict(name=child)])
        assert not frappe.get_list("HD Ticket", filters={"name": child})
        for path in paths:
            assert not frappe.has_permission("File", "read", doc=path.name)
            assert not frappe.get_list("File", filters={"name": path.name})
        frappe.set_user("Administrator")
        frappe.db.set_value("HD Ticket", child, "raised_by", owner, update_modified=False)
        denied(lambda: runner.rollback(key))
        denied(lambda: runner.reverse_delta(key))
        frappe.conf.dinext_issue_writer = "freeze"
        paths[1].write_bytes(b"changed")
        denied(lambda: runner.reverse_delta(key))
        assert frappe.db.exists("HD Ticket", child) and not frappe.db.get_value(INTAKE, child, "issue")
        paths[1].write_bytes(paths[1].name.encode())
        runner.reverse_delta(key)
        restored = reverse_new(child)
        assert reverse_new(child) == restored
        runner.rollback(key)
        assert frappe.db.get_value("Issue", restored, "issue_split_from") == key
        assert frappe.db.get_value("Issue", restored, "project") == key
        assert frappe.db.get_value("Communication", earlier, "reference_name") == key
        assert frappe.db.get_value("Communication", anchor, "reference_name") == restored
        assert frappe.db.get_value("Communication Link", link.name, "link_name") == restored
        assert frappe.db.get_value("Comment", note.name, "reference_name") == restored
        assert frappe.db.get_value("File", paths[0].name, "attached_to_name") == restored
        assert frappe.db.count("Email Queue") == before
        assert frappe.db.count("HD Ticket") == count - 1
        new_tree(data, split_ticket)
    finally:
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = previous
        frappe.flags.update(flags)
        frappe.db.rollback()
        for path in paths:
            path.unlink(missing_ok=True)
    return True


def new_tree(data, split_ticket):
    from .portal import submit
    owner, key = data["owner"], data["key"]
    frappe.conf.dinext_issue_writer = "helpdesk"
    frappe.set_user(owner)
    root = submit("issues", key, "First message", "Средний", key)["name"]
    doc = frappe.get_doc("HD Ticket", root)
    doc.create_communication_via_contact("<p>Second</p>")
    second = doc.flags.last_contact_communication
    doc.reload()
    doc.create_communication_via_contact("<p>Third</p>")
    third = doc.flags.last_contact_communication
    child = str(split_ticket(key + " second", second))
    grandchild = str(split_ticket(key + " third", third))
    assert len({root, child, grandchild}) == 3
    frappe.set_user("Administrator")
    frappe.conf.dinext_issue_writer = "freeze"
    denied(lambda: reverse_new(child))
    root_issue = reverse_new(root)
    child_issue = reverse_new(child)
    leaf_issue = reverse_new(grandchild)
    assert frappe.db.get_value("Issue", leaf_issue, "issue_split_from") == child_issue
    assert frappe.db.get_value("Issue", child_issue, "issue_split_from") == root_issue
    assert frappe.db.get_value("Communication", second, "reference_name") == child_issue
    assert frappe.db.get_value("Communication", third, "reference_name") == leaf_issue
    assert reverse_new(root) == root_issue
