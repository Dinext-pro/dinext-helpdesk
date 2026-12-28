"""Real competing Bench process plus rollback-only import, interruption and replay."""
import json
import os
import subprocess
from unittest.mock import patch

import frappe

from . import browser, runner
from .test_portal import denied
from .test_site import seed


def compete(run_id, keys):
    browser.guard()
    from . import runs
    try:
        for action in (lambda: runs.apply(run_id, keys, batch_size=1), lambda: runner.transfer(keys)):
            try:
                action()
            except runs.Busy:
                continue
            raise AssertionError("The competing operator obtained the same site lock")
        return "blocked"
    finally:
        frappe.db.rollback()


def run():
    browser.guard()
    from . import runs
    writer = frappe.conf.get("dinext_issue_writer")
    try:
        runner.prepare()
        parent, child = seed(), seed()
        frappe.db.set_value("Issue", child, "issue_split_from", parent)
        keys = [child, parent]
        baseline = frappe.db.count("HD Ticket")
        plan = runs.dry_run(parent, keys)
        assert plan == runs.dry_run(parent, keys[::-1]) and plan["ready"]
        assert not frappe.db.exists(runs.RUN, parent)
        first = runs.apply(parent, keys, batch_size=1)
        assert first["checkpoint"] == 1 and not first["complete"]
        result = subprocess.run(["bench", "--site", "localhost", "execute", __name__ + ".compete",
                                 "--args", json.dumps([parent, keys])], cwd=os.path.abspath(".."),
                                capture_output=True, text=True, timeout=90, check=True)
        assert json.loads(result.stdout.strip().splitlines()[-1]) == "blocked"
        assert runs.apply(parent, keys, batch_size=1) == first
        denied(lambda: runs.apply(parent, [parent]))
        denied(lambda: runs.apply(parent, keys, checkpoint=2))
        denied(lambda: runs.apply(parent, keys, phase="activate"))
        with patch.object(runs, "save", side_effect=RuntimeError("interrupted")):
            try:
                runs.apply(parent, keys, checkpoint=1)
            except RuntimeError as error:
                assert str(error) == "interrupted"
            else:
                raise AssertionError("Expected interruption")
        assert not frappe.db.exists(runner.JOURNAL, child)
        assert frappe.db.count("HD Ticket") == baseline + 1
        done = runs.apply(parent, keys, checkpoint=1)
        assert done["complete"] and done["checkpoint"] == 2
        assert runs.apply(parent, keys) == done
        assert frappe.db.count("HD Ticket") == baseline + 2
        assert runs.reconcile(parent)["ok"]
        denied(lambda: runs.apply(child, keys))
        target = frappe.db.get_value(runner.JOURNAL, parent, "ticket_id")
        assert runs.apply(parent, keys, phase="activate")["complete"]
        assert runner.destination(parent)
        assert runs.reconcile(parent)["ok"]
        assert frappe.db.get_value(runner.JOURNAL, parent, "ticket_id") == target
        denied(lambda: runs.rollback(parent, 1))
        frappe.db.set_value("HD Ticket", target, "subject", parent + " revised")
        assert not runs.reconcile(parent)["ok"]
        frappe.conf.dinext_issue_writer = "helpdesk"
        denied(lambda: runs.rollback(parent, 0))
        assert frappe.db.exists(runner.JOURNAL, child)
        frappe.conf.dinext_issue_writer = "freeze"
        rolled = runs.rollback(parent, 0, batch_size=1)
        assert not rolled["complete"] and not frappe.db.exists(runner.JOURNAL, child)
        assert runs.rollback(parent, 0) == rolled
        assert runs.rollback(parent, 1)["complete"]
        assert runs.rollback(parent, 1)["complete"]
        assert frappe.db.count("HD Ticket") == baseline
        assert frappe.db.get_value("Issue", parent, "subject") == parent + " revised"
        assert runs.reconcile(parent)["ok"]
        denied(lambda: runs.apply(parent, keys))
    finally:
        frappe.conf.dinext_issue_writer = writer
        frappe.db.rollback()
    return True
