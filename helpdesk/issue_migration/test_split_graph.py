"""D05/T19: child-first batches, interrupted imports and damaged source graphs."""
import frappe

from . import browser, inventory, runner
from .test_lifecycle import rejected
from .test_site import seed


def run():
    browser.guard()
    try:
        runner.prepare()
        root, middle, leaf, orphan, loop, first, second, affected = keys = [seed() for _ in range(8)]
        parents = {middle: root, leaf: middle, orphan: root + "-missing", loop: loop,
                   first: second, second: first, affected: second}
        for key in keys:
            frappe.db.set_value("Issue", key, {"project": root, "issue_split_from": parents.get(key)})
        counts = inventory.build_manifest(project=root)["split"]
        assert counts["edges"] == 7
        assert counts["exceptions"] == {"missing": 1, "self": 1, "cycle": 2, "blocked": 1}
        assert len(counts["records"]) == 5
        for key in keys[3:]:
            assert not runner.dry_run(key)["ready"]
        initial = frappe.db.count("HD Ticket")
        rejected(lambda: runner.transfer(keys))
        rejected(lambda: runner.apply(leaf))
        assert frappe.db.count("HD Ticket") == initial
        staged = runner.transfer([leaf, orphan, loop, first, second, affected], archive_unknown=True)
        for key, target in staged.items():
            assert not frappe.db.get_value("HD Ticket", target, "ticket_split_from")
            assert frappe.parse_json(frappe.db.get_value(runner.JOURNAL, key, "archive"))["source"]["issue_split_from"] == parents[key]
            rejected(lambda: runner.activate(key))
            rejected(lambda: runner.move_links(key))
        mapped = runner.transfer([leaf, middle, root])
        assert list(mapped) == [root, middle, leaf]
        assert mapped[leaf] == staged[leaf]
        assert runner.apply(leaf) == staged[leaf]
        rejected(lambda: runner.activate(leaf))
        for key, target in mapped.items():
            if key != root:
                assert str(frappe.db.get_value("HD Ticket", target, "ticket_split_from")) == mapped[parents[key]]
            runner.activate(key)
        rejected(lambda: runner.deactivate(root))
        assert runner.transfer([middle, leaf, root]) == mapped
        runner.revert(keys)
        runner.revert(keys)
        assert frappe.db.count("HD Ticket") == initial
        for key, parent in parents.items():
            assert frappe.db.get_value("Issue", key, "issue_split_from") == parent
    finally:
        frappe.db.rollback()
    return True
