"""Exercise the old web form routes and real HD inserts with customer permissions."""
from pathlib import Path

import frappe

from . import browser, runner
from .intake import INTAKE, reverse_new, restored_issue


def denied(call):
    try:
        call()
    except (frappe.PermissionError, frappe.ValidationError):
        return
    raise AssertionError("Portal operation unexpectedly allowed")


def run():
    browser.guard()
    from .portal import describe, destination, submit
    from helpdesk.helpdesk.doctype.hd_ticket.api import get_one
    from helpdesk.api.article import search
    from redis.exceptions import ResponseError
    from unittest.mock import patch

    flags = {k: frappe.flags.get(k) for k in ("in_test", "initial_sync", "mute_emails")}
    writer = frappe.conf.get("dinext_issue_writer")
    paths = []
    try:
        frappe.flags.update(in_test=True, initial_sync=True, mute_emails=True)
        runner.prepare()
        data = browser.seed()
        owner, other, key = data["owner"], data["other"], data["key"]
        before = frappe.db.count("HD Ticket")
        term = "заявка" + key[-12:]
        for status in ("Published", "Draft", "Archived"):
            frappe.get_doc(doctype="HD Article", name=key + status, title=term,
                           content="<b>FAQ</b>", status=status).db_insert()
        frappe.set_user(owner)
        with patch("helpdesk.api.article.hd_search", side_effect=ResponseError("unknown command 'FT.SEARCH'")):
            assert [row["name"] for row in search(term)] == [key + "Published"]
        frappe.conf.dinext_issue_writer = "issue"
        assert not destination("/issues/new")
        denied(lambda: describe("issues"))
        frappe.conf.dinext_issue_writer = "helpdesk"
        assert destination("/issues/new/") == "/helpdesk/my-tickets/new?dinext_form=issues"
        assert not destination("/issues/other/new")
        assert describe("issues")["priorities"] == ["Низкий", "Средний", "Высокий"]
        denied(lambda: describe("../issues"))
        frappe.set_user("Administrator")
        regular_form = frappe.get_doc("Web Form", {"route": "issues"})
        default_priority = next(row for row in regular_form.web_form_fields if row.fieldname == "priority")
        frappe.db.set_value("Web Form Field", default_priority.name, "default", "non-shipped")
        frappe.set_user(owner)
        denied(lambda: describe("issues"))
        frappe.set_user("Administrator")
        frappe.db.set_value("Web Form Field", default_priority.name, "default", default_priority.default)
        frappe.set_user(owner)
        args = dict(route="issues", subject=key, description="<p>Portal " + key + "</p>",
                    priority="Высокий", request_id=key)
        denied(lambda: submit(**dict(args, priority="Urgent")))
        denied(lambda: submit(**dict(args, attachments=[{"name": key}])))
        for suffix, user in (("-own", owner), ("-other", other)):
            name = key + suffix + ".bin"
            path = Path(frappe.get_site_path("private", "files", name))
            with path.open("xb") as stream:
                paths.append(path)
                stream.write(name.encode())
            frappe.get_doc(doctype="File", name=name, file_url="/private/files/" + name, file_name=name,
                           owner=user, file_size=len(name), is_private=1, is_folder=0).db_insert()
            frappe.db.set_value("File", name, "owner", user, update_modified=False)
        denied(lambda: submit(**dict(args, attachments=[{"name": paths[1].name}])))
        args["attachments"] = [{"name": paths[0].name}]
        created = submit(**args)
        target = str(created["name"])
        assert submit(**args)["name"] == target
        denied(lambda: submit(**dict(args, subject="changed")))
        doc = frappe.get_doc("HD Ticket", target)
        assert doc.raised_by == owner and doc.owner == owner and doc.via_customer_portal
        assert doc.ticket_type == "ЗНО" and doc.priority == "High"
        assert frappe.db.count("HD Ticket") == before + 1
        messages = get_one(target)["communications"]
        assert len(messages) == 1 and key in messages[0].content
        first = messages[0].name
        assert frappe.db.get_value("File", paths[0].name, "attached_to_name") == first
        link = frappe.db.get_value("File", {"attached_to_name": target, "attached_to_doctype": "HD Ticket"},
                                   ["name", "file_url", "is_private"], as_dict=True)
        assert link.is_private and link.file_url.startswith("/private/files/")
        denied(lambda: submit(**dict(args, request_id=key + "-reuse")))
        doc.create_communication_via_contact("<p>Second " + key + "</p>")
        assert len(get_one(target)["communications"]) == 2
        frappe.set_user(other)
        denied(lambda: get_one(target))
        frappe.set_user("Guest")
        assert not destination("/issues/new")
        denied(lambda: submit(**args))
        frappe.set_user("Administrator")
        form = frappe.get_doc("Web Form", {"route": "support-teaching"})
        field = next(row for row in form.web_form_fields if row.fieldname == "issue_type")
        frappe.db.set_value("Web Form Field", field.name, "default", "non-shipped")
        frappe.set_user(owner)
        denied(lambda: describe("support-teaching"))
        frappe.set_user("Administrator")
        frappe.db.set_value("Web Form Field", field.name, "default", "Инцидент")
        frappe.set_user(owner)
        assert destination("/support-teaching/new") == "/helpdesk/my-tickets?dinext_form=support-teaching"
        denied(lambda: submit(**dict(args, route="support-teaching", attachments=[])))
        frappe.conf.dinext_issue_writer = "freeze"
        denied(lambda: submit(**args))
        frappe.set_user("Administrator")
        issue = reverse_new(target)
        assert issue == reverse_new(target)
        restored = frappe.get_doc("Issue", issue)
        assert restored.owner == owner and restored.raised_by == owner and restored.via_customer_portal
        assert restored.priority == "Высокий" and restored.issue_type == "ЗНО"
        assert frappe.db.get_value("Communication", first, "reference_name") == issue
        assert frappe.db.get_value("File", paths[0].name, "attached_to_name") == first
        assert paths[0].read_bytes() == paths[0].name.encode()
        files = frappe.get_all("File", filters={"attached_to_name": issue, "attached_to_doctype": "Issue"},
                               fields=["name", "file_url", "is_private"])
        assert files == [link]
        assert Path(frappe.get_site_path(link.file_url.lstrip("/"))).read_bytes() == paths[0].read_bytes()
        assert frappe.db.count("Communication", {"reference_doctype": "Issue", "reference_name": issue}) == 2
        assert frappe.db.count("HD Ticket") == before
        assert frappe.db.get_value(INTAKE, target, "channel") == "issues"
        frappe.set_user(owner)
        assert restored_issue("/helpdesk/my-tickets/" + target) == "/issues/" + issue
        frappe.set_user(other)
        assert not restored_issue("/helpdesk/my-tickets/" + target)
    finally:
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = writer
        frappe.flags.update(flags)
        frappe.db.rollback()
        for path in paths:
            path.unlink(missing_ok=True)
    return True
