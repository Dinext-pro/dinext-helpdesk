import json
import sys
from datetime import datetime, timedelta, timezone

import frappe
from frappe.auth import CookieManager, LoginManager
from frappe.utils import set_request

user = "helpdesk-ru-ci@example.invalid"
frappe.init(site=sys.argv[1], sites_path=".")
frappe.connect()
try:
    from helpdesk.helpdesk.doctype.hd_ticket.hd_ticket import HDTicket
    from helpdesk.test_utils import make_ticket

    frappe.set_user("Administrator")
    frappe.flags.mute_emails = True
    frappe.get_doc(
        doctype="User",
        email=user,
        first_name="Демо",
        last_name="Пользователь",
        language="ru",
        user_type="System User",
        roles=[{"role": "Employee"}, {"role": "HD Customer"}],
        send_welcome_email=0,
        enabled=1,
    ).insert()
    for index in range(1, 22):
        ticket = make_ticket(subject=f"Обращение о доступе к личному кабинету № {index}",
                             raised_by=user, priority="Medium", via_customer_portal=1)
    ticket.reload()
    ticket.status = "Closed"
    ticket.save()
    default_list = HDTicket.default_list_data(show_customer_portal_fields=True)
    frappe.get_doc(
        doctype="HD View",
        dt="HD Ticket",
        label="Мои обращения",
        user=user,
        is_default=1,
        is_customer_portal=1,
        route_name="TicketsCustomer",
        type="list",
        rows=json.dumps(default_list["rows"]),
        columns=json.dumps(default_list["columns"]),
        filters=json.dumps({"raised_by": ["=", "@me"]}),
    ).insert()
    set_request(path="/")
    frappe.local.cookie_manager = CookieManager()
    frappe.local.login_manager = LoginManager()
    end = (datetime.now(timezone.utc) + timedelta(minutes=8)).isoformat()
    frappe.local.login_manager.login_as(user, end, "Administrator")
    frappe.db.commit()
    print(frappe.session.sid)
finally:
    frappe.destroy()
