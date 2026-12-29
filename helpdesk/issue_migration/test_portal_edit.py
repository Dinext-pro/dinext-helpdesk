"""Portal edits must survive both rollback paths without mutating the original message."""
from pathlib import Path

import frappe

from . import browser, runner
from .intake import reverse_new
from .portal import submit
from .test_portal import denied


def run():
    browser.guard()
    from .portal_edit import save
    from helpdesk.helpdesk.doctype.hd_ticket.api import get_one

    flags = {k: frappe.flags.get(k) for k in ("in_test", "initial_sync", "mute_emails")}
    writer = frappe.conf.get("dinext_issue_writer")
    paths = []
    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        runner.prepare()
        data = browser.seed()
        owner, other, key = data["owner"], data["other"], data["key"]
        runner.rollback(key)
        frappe.db.set_value("Issue", key, {"via_customer_portal": 1, "description": "Original"})
        target = str(runner.apply(key))
        runner.activate(key)
        frappe.conf.dinext_issue_writer = "helpdesk"
        frappe.set_user(owner)
        new = submit("issues", key, "Original", "Средний", key)["name"]
        for name in (new, target):
            edit = get_one(name)["portal_edit"]
            token = edit["previous"]
            changes = dict(subject=key + " corrected", priority="Высокий", description="<p>Revision</p>")
            frappe.set_user(other)
            denied(lambda: save(name, token, changes))
            frappe.set_user(owner)
            for invalid in ({"status": "Closed"}, {"priority": "Urgent"}, {"subject": " "}):
                denied(lambda: save(name, token, invalid))
            denied(lambda: save(name, token, changes, [{"name": key}]))
            save(name, token, {"priority": "Низкий"})
            try:
                save(name, token, changes)
            except frappe.TimestampMismatchError:
                pass
            else:
                raise AssertionError("An outdated revision did not report a conflict")
            updated = get_one(name)
            assert updated["portal_edit"]["priority"] == "Низкий"
            assert updated["portal_edit"]["description"] == "Original"
            assert not any("Revision" in c.content for c in updated["communications"])
            token = updated["portal_edit"]["previous"]
            filename = key + "-upload-" + name + ".txt"
            path = Path(frappe.get_site_path("private", "files", filename))
            with path.open("xb") as stream:
                paths.append(path)
                stream.write(filename.encode())
            frappe.get_doc(doctype="File", name=filename, file_url="/private/files/" + filename,
                           file_name=filename, owner=owner, file_size=len(filename), is_private=1,
                           is_folder=0).db_insert()
            save(name, token, changes, [{"name": filename}])
            assert frappe.db.get_value("File", filename, "attached_to_doctype") == "Communication"
            denied(lambda: save(name, token, changes))
            current = get_one(name)
            assert current["portal_edit"]["description"] == changes["description"]
            assert current["portal_edit"]["priority"] == changes["priority"]
            assert frappe.db.get_value("HD Ticket", name, "description") == "Original"
            assert any("Revision" in c.content for c in current["communications"])
            assert not frappe.flags.get("dinext_portal_revision")
        assert not frappe.has_permission("HD Ticket", "write", doc=target)
        route = frappe.db.get_value("Web Form", {"route": "issues"})

        def reply():
            ticket = frappe.get_doc("HD Ticket", target)
            ticket.check_permission("read")
            ticket.run_method("create_communication_via_contact", message="Historical follow-up")

        frappe.db.set_value("Web Form", route, "allow_comments", 0)
        frappe.db.savepoint("no_comments")
        denied(reply)
        frappe.db.rollback(save_point="no_comments")
        frappe.db.set_value("Web Form", route, "allow_comments", 1)
        reply()
        assert not frappe.has_permission("HD Ticket", "write", doc=target)
        assert any("Historical follow-up" in c.content for c in get_one(target)["communications"])
        frappe.db.set_value("Web Form", route, "allow_edit", 0)
        assert not get_one(new)["portal_edit"]
        denied(lambda: save(new, token, changes))
        frappe.db.set_value("Web Form", route, "allow_edit", 1)
        frappe.conf.dinext_issue_writer = "freeze"
        denied(lambda: save(new, current["portal_edit"]["previous"], changes))
        frappe.set_user("Administrator")
        frappe.db.savepoint("before_missing_revision")
        frappe.db.delete("Communication", {"reference_doctype": "HD Ticket", "reference_name": new,
                                           "content": ["like", "%Revision%"]})
        denied(lambda: reverse_new(new))
        frappe.db.rollback(save_point="before_missing_revision")
        restored = reverse_new(new)
        runner.reverse_delta(key)
        runner.rollback(key)
        for issue in (restored, key):
            doc = frappe.get_doc("Issue", issue)
            assert doc.subject == changes["subject"] and doc.priority == changes["priority"]
            assert doc.description == changes["description"]
    finally:
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = writer
        frappe.flags.update(flags)
        frappe.db.rollback()
        for path in paths:
            path.unlink(missing_ok=True)
    return True
