"""D20/T56: an interrupted import with concurrent native and portal work."""
from pathlib import Path
from unittest.mock import patch

import frappe

from . import browser, portal, runner, runs
from .intake import reverse_new
from .test_portal import denied
from .test_site import seed


def run():
    browser.guard()
    writer = frappe.conf.get("dinext_issue_writer")
    flags = {k: frappe.flags.get(k) for k in ("initial_sync", "mute_emails", "in_test")}
    paths = []
    try:
        frappe.flags.update(initial_sync=True, mute_emails=True, in_test=True)
        runner.prepare()
        data = browser.seed()
        key, owner, other = data["key"], data["owner"], data["other"]
        runner.rollback(key)
        second = seed()
        frappe.db.set_value("Issue", second, "issue_split_from", key)
        keys = [key, second]
        independent = frappe.new_doc("HD Ticket")
        independent.update(dict(subject=key, owner=owner, raised_by=owner, status="Open"))
        independent.generate_key()
        independent.db_insert()
        name = str(independent.name)
        share = frappe.get_doc(doctype="DocShare", share_doctype="HD Ticket", share_name=name,
                               user=other, read=1, write=0, share=0)
        share.db_insert()
        assert runs.apply(key, keys, batch_size=1)["checkpoint"] == 1
        with patch.object(runs, "save", side_effect=RuntimeError("interrupted")):
            try:
                runs.apply(key, keys, checkpoint=1)
            except RuntimeError as exc:
                assert str(exc) == "interrupted"
            else:
                raise AssertionError("Uncommitted batch survived")
        assert not frappe.db.exists(runner.JOURNAL, second)
        frappe.db.set_value("HD Ticket", name, "subject", key + " updated")
        assert not runs.reconcile(key)["ok"]
        denied(lambda: runs.apply(key, keys, checkpoint=1))
        stamp = runs.native_changes(key)["fingerprint"]
        extra = frappe.new_doc("HD Ticket")
        extra.update(dict(subject=key, owner=owner, raised_by=owner, status="Open"))
        extra.generate_key()
        extra.db_insert()
        for suffix in ("native", "portal"):
            filename = key + "-" + suffix + ".bin"
            path = Path(frappe.get_site_path("private", "files", filename))
            with path.open("xb") as stream:
                paths.append(path)
                stream.write(filename.encode())
            file = frappe.get_doc(doctype="File", name=filename, file_name=filename, owner=owner,
                                  file_url="/private/files/" + filename, is_private=1, file_size=len(filename))
            if suffix == "native":
                file.attached_to_doctype, file.attached_to_name = "HD Ticket", name
            file.db_insert()
            frappe.db.set_value("File", filename, "owner", owner, update_modified=False)
        frappe.conf.dinext_issue_writer = "helpdesk"
        frappe.set_user(owner)
        submitted = portal.submit("issues", key, key, "Средний", key, attachments=[{"name": paths[1].name}])
        new = submitted["name"]
        frappe.set_user("Administrator")
        assert len({new, name, str(extra.name)}) == 3
        link = frappe.db.get_value("File", {"attached_to_doctype": "HD Ticket", "attached_to_name": new},
                                   ["name", "file_url", "is_private"], as_dict=True)
        assert link and link.is_private
        frappe.conf.dinext_issue_writer = "freeze"
        denied(lambda: runs.accept_native(key, stamp, key))
        change = runs.native_changes(key)
        assert set(change["tickets"]) == {runner.digest(name), runner.digest(str(extra.name))}
        denied(lambda: runs.accept_native(key, change["fingerprint"], ""))
        runs.accept_native(key, change["fingerprint"], key)
        denied(lambda: runs.accept_native(key, change["fingerprint"], key))
        assert not runs.native_changes(key)["tickets"]
        assert len(runs.load(key).manifest["native_events"]) == 1
        assert runs.apply(key, keys, checkpoint=1)["complete"]
        targets = runs.load(key).manifest["targets"]
        assert targets[key]["ticket"] != name and targets[second]["ticket"] != str(extra.name)
        # Swap two registered IDs without changing the native set or either subject.
        frappe.db.savepoint("conflicting_pair")
        frappe.db.set_value(runner.JOURNAL, key, "ticket_id", key)
        frappe.db.set_value(runner.JOURNAL, second, "ticket_id", targets[key]["ticket"])
        frappe.db.set_value(runner.JOURNAL, key, "ticket_id", targets[second]["ticket"])
        denied(lambda: runs.apply(key, keys))
        denied(lambda: runs.apply(key, keys, phase="activate"))
        assert not frappe.db.get_value(runner.JOURNAL, key, "active")
        frappe.db.rollback(save_point="conflicting_pair")
        assert runs.apply(key, keys)["complete"]
        assert runs.apply(key, keys, phase="activate")["complete"]
        assert runs.reconcile(key)["ok"]
        assert runs.rollback(key, 0)["complete"]
        restored = reverse_new(new)
        assert runs.rollback(key, 0)["complete"] and reverse_new(new) == restored
        assert runs.reconcile(key)["ok"]
        assert frappe.db.count("Issue", {"owner": owner, "subject": key}) == 2
        assert frappe.db.exists("HD Ticket", {"name": name, "subject": key + " updated"})
        assert frappe.db.exists("HD Ticket", extra.name)
        assert frappe.db.get_value("DocShare", share.name, "share_name") == name
        assert frappe.db.get_value("File", paths[0].name, "attached_to_name") == name
        assert frappe.db.get_value("File", {"attached_to_doctype": "Issue", "attached_to_name": restored},
                                   ["name", "file_url", "is_private"], as_dict=True) == link
        assert Path(frappe.get_site_path(link.file_url.lstrip("/"))).read_bytes() == paths[1].read_bytes()
        assert frappe.db.get_value("File", paths[1].name, "attached_to_doctype") == "Communication"
        assert all(p.read_bytes() == p.name.encode() for p in paths)
    finally:
        frappe.set_user("Administrator")
        frappe.conf.dinext_issue_writer = writer
        frappe.flags.update(flags)
        frappe.db.rollback()
        for path in paths:
            path.unlink(missing_ok=True)
    return True
