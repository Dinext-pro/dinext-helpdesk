"""Create a short session for a synthetic Helpdesk manager on the test site."""

import sys
from datetime import datetime, timedelta, timezone

import frappe
from frappe.auth import CookieManager, LoginManager
from frappe.utils import set_request

site, email = sys.argv[1:]
if site not in {"localhost", "helpdesk.test"} or not email.startswith("helpdesk-ci-") or not email.endswith("@example.invalid"):
    raise ValueError("Use a synthetic Helpdesk login on a test site")

frappe.init(site=site, sites_path=".")
frappe.connect()
try:
    frappe.set_user("Administrator")
    frappe.flags.mute_emails = True
    frappe.get_doc(
        doctype="User",
        email=email,
        first_name="Helpdesk SLA acceptance",
        language="en",
        user_type="System User",
        send_welcome_email=0,
        roles=[{"role": role} for role in ("Agent", "Agent Manager", "System Manager")],
    ).insert()
    frappe.get_doc(doctype="HD Agent", user=email, agent_name="Helpdesk SLA acceptance", is_active=1).insert()
    set_request(path="/")
    frappe.local.cookie_manager = CookieManager()
    frappe.local.login_manager = LoginManager()
    end = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
    frappe.local.login_manager.login_as(email, end, "Administrator")
    frappe.db.commit()
    print(frappe.session.sid)
finally:
    frappe.destroy()
