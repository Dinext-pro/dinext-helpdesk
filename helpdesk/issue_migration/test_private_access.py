"""Private URLs cannot bypass ticket or internal-comment ACL through file ownership."""
from pathlib import Path

import frappe
import requests

from . import browser, runner


def run():
    browser.guard()
    data = browser.seed()
    ticket, key = data["ticket"], data["key"]
    payload = b"Dinext\x00" + key.encode()
    root = "http://localhost:8000"
    paths = []
    try:
        note = frappe.get_doc(doctype="Comment", name=key, reference_doctype="HD Ticket",
                              reference_name=ticket, comment_type="Comment", content=key)
        note.db_insert()
        for suffix, kind, parent, owner in (("direct", "HD Ticket", ticket, data["other"]),
                                             ("note", "Comment", key, data["owner"])):
            filename = key + "-" + suffix + ".bin"
            path = Path(frappe.get_site_path("private", "files", filename))
            with path.open("xb") as stream:
                paths.append(path)
                stream.write(payload)
            frappe.get_doc(doctype="File", name=filename, file_name=filename, file_size=len(payload),
                           file_url="/private/files/" + filename, is_private=1, attached_to_doctype=kind,
                           attached_to_name=parent, owner=owner).db_insert()
            frappe.db.set_value("File", filename, "owner", owner, update_modified=False)
            assert frappe.db.get_value("File", filename, "owner") == owner
        alias = frappe.get_doc(doctype="File", name=key + "-alias", file_name=key + "-alias",
                               file_url="/private/files/" + paths[1].name, is_private=1,
                               attached_to_doctype="HD Ticket", attached_to_name=ticket)
        alias.db_insert()
        frappe.db.commit()
        for role in ("owner", "other"):
            with requests.Session() as client:
                client.post(root + "/api/method/login", data={"usr": data[role], "pwd": data["password"]},
                            timeout=160).raise_for_status()
                for index, path in enumerate(paths):
                    identifiers = [None, path.name] + ([alias.name] if index else [])
                    for fid in identifiers:
                        query = {"fid": fid} if fid else {}
                        reply = client.get(root + "/private/files/" + path.name, params=query, timeout=160,
                                           allow_redirects=False)
                        if role == "owner" and index == 0:
                            assert reply.status_code == 200 and reply.content == payload, (role, index, reply.status_code)
                            assert reply.headers["Content-Type"].split(";", 1)[0] == "application/octet-stream"
                        else:
                            assert reply.status_code in (403, 404) and payload not in reply.content, (
                                role, index, reply.status_code)
                client.get(root + "/api/method/logout", timeout=160)
            frappe.set_user(data[role])
            try:
                visible = frappe.get_list("File", filters={"name": ["in", [alias.name, *[p.name for p in paths]]]},
                                          pluck="name")
                assert set(visible) == ({paths[0].name} if role == "owner" else set()), (role, len(visible))
            finally:
                frappe.set_user("Administrator")
    finally:
        frappe.db.rollback()
        if frappe.db.exists(runner.JOURNAL, key):
            frappe.db.delete("File", {"name": key + "-alias", "attached_to_name": ticket})
            for path in paths:
                frappe.db.delete("File", {"name": path.name, "file_url": "/private/files/" + path.name})
            frappe.db.delete("Comment", {"name": key, "reference_doctype": "HD Ticket", "reference_name": ticket})
            browser.cleanup(key)
            frappe.db.commit()
        for path in paths:
            path.unlink(missing_ok=True)
    return True
