"""Select a group while retaining Frappe's standard test discovery and fixtures."""

import sys
from unittest import TestSuite

import frappe
from frappe import test_runner


TEST_GROUPS = {"test_hd_ticket.py": "tickets", "test_erpnext_hd_settings.py": "hrms"}


def main():
    site, group, report = sys.argv[1:]
    if group not in {"tickets", "other", "hrms"}:
        raise SystemExit("Unknown Helpdesk test group")
    original = test_runner._add_test

    def add_selected(app, path, filename, verbose, test_suite=None):
        module_suite = TestSuite()
        original(app, path, filename, verbose, module_suite)
        if TEST_GROUPS.get(filename, "other") == group:
            test_suite.addTest(module_suite)

    frappe.init(site)
    frappe.flags.skip_test_records = False
    test_runner._add_test = add_selected
    try:
        result = test_runner.main(site=site, app="helpdesk", junit_xml_output=report)
    finally:
        test_runner._add_test = original
    if not result.wasSuccessful() or not result.testsRun:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
