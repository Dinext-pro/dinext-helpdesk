# Copyright (c) 2026, Frappe Technologies and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

# On IntegrationTestCase, the doctype test records and all
# link-field test record dependencies are recursively loaded
# Use these module variables to add/remove to/from that list
EXTRA_TEST_RECORD_DEPENDENCIES = []  # eg. ["User"]
IGNORE_TEST_RECORD_DEPENDENCIES = []  # eg. ["User"]


class IntegrationTestERPNextHDSettings(FrappeTestCase):
    """
    Integration tests for ERPNextHDSettings.
    Use this class for testing interactions between multiple components.
    """

    def test_validate_with_erpnext_installed(self):
        settings_doc = frappe.get_single("ERPNext HD Settings")
        settings_doc.enabled = 1
        installed = frappe.get_installed_apps()
        if "erpnext" in installed:
            # Exercise real save hooks, including those owned by other apps.
            settings_doc.save()
            self.assertTrue(frappe.db.get_single_value("ERPNext HD Settings", "enabled"))
        else:
            with self.assertRaises(frappe.ValidationError):
                settings_doc.validate()
            with patch("frappe.get_installed_apps", return_value=[*installed, "erpnext"]):
                settings_doc.validate()
