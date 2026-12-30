app_name = "helpdesk"
app_title = "Helpdesk"
app_publisher = "Frappe Technologies"
app_description = "Customer Service Software"
app_icon = "octicon octicon-file-directory"
app_color = "grey"
app_email = "hello@frappe.io"
app_license = "AGPLv3"
required_apps = ["telephony"]
require_type_annotated_api_methods = True

add_to_apps_screen = [
    {
        "name": "helpdesk",
        "logo": "/assets/helpdesk/desk/favicon.svg",
        "title": "Helpdesk",
        "route": "/helpdesk",
        "has_permission": "helpdesk.api.permission.has_app_permission",
    }
]

get_site_info = "helpdesk.activation.get_site_info"

after_install = "helpdesk.setup.install.after_install"
after_migrate = [
    "helpdesk.issue_migration.setup.adopt_prototype_journals",
    "helpdesk.issue_migration.setup.retire_prototype_navigation",
    "helpdesk.issue_migration.virtual_task.link_fields",
    "helpdesk.issue_migration.setup.install_team_lead_rule",
    "helpdesk.search.build_index_in_background",
    "helpdesk.search.download_corpus",
]

# Full Text Search
# ------------------

sqlite_search = ["helpdesk.search_sqlite.HelpdeskSearch"]

scheduler_events = {
    "all": [
        "helpdesk.search.build_index_if_not_exists",
        "helpdesk.search.download_corpus",
    ],
    "daily": [
        "helpdesk.helpdesk.doctype.hd_ticket.hd_ticket.close_tickets_after_n_days"
    ],
    "hourly_long": [
        "helpdesk.helpdesk.doctype.hd_ticket.hd_ticket.update_sla_status_in_ticket"
    ],
    "cron": {
        "*/5 * * * *": [
            "helpdesk.helpdesk.doctype.hd_agent.hd_agent.reset_expired_availability"
        ]
    },
}


website_route_rules = [
    {
        "from_route": "/helpdesk/<path:app_path>",
        "to_route": "helpdesk",
    },
]

user_invitation = {
    "allowed_roles": {
        "Agent Manager": [
            "Agent",
            "Agent Manager",
            "HD Customer",
            "HD Customer Manager",
        ],
        "System Manager": [
            "Agent",
            "Agent Manager",
            "System Manager",
            "HD Customer",
            "HD Customer Manager",
        ],
    },
    "after_accept": "helpdesk.helpdesk.hooks.user_invitation.after_accept",
    "extra_invite_params": ["customer", "contact"],
}

doc_events = {
    "Assignment Rule": {
        "on_trash": "helpdesk.extends.assignment_rule.on_assignment_rule_trash",
        "validate": "helpdesk.extends.assignment_rule.on_assignment_rule_validate",
    },
    "Customer": {
        "after_insert": "helpdesk.integrations.erpnext.customer.after_insert",
        "on_update": "helpdesk.integrations.erpnext.customer.on_update",
        "before_rename": "helpdesk.integrations.erpnext.customer.before_rename",
        "after_rename": "helpdesk.integrations.erpnext.customer.after_rename",
        "on_trash": "helpdesk.integrations.erpnext.customer.on_trash",
    },
    "User Permission": {
        "before_validate": "helpdesk.integrations.erpnext.user_permission.before_validate",
        "after_insert": "helpdesk.integrations.erpnext.user_permission.after_insert",
        "on_update": "helpdesk.integrations.erpnext.user_permission.on_update",
        "on_trash": "helpdesk.integrations.erpnext.user_permission.on_trash",
    },
    "DocShare": {
        "before_validate": "helpdesk.integrations.erpnext.doc_share.before_validate",
        "after_insert": "helpdesk.integrations.erpnext.doc_share.after_insert",
        "on_update": "helpdesk.integrations.erpnext.doc_share.on_update",
        "on_trash": "helpdesk.integrations.erpnext.doc_share.on_trash",
    },
    "Notification Log": {
        "before_insert": "helpdesk.extends.notification_log.before_insert",
    },
    "Comment": {
        "before_insert": "helpdesk.extends.comment.before_insert",
        "validate": "helpdesk.extends.comment.validate",
        "on_trash": "helpdesk.extends.comment.on_trash",
    },
}

# For List View
permission_query_conditions = {
    "HD Ticket": "helpdesk.helpdesk.doctype.hd_ticket.hd_ticket.permission_query",
    "HD Saved Reply": "helpdesk.helpdesk.doctype.hd_saved_reply.hd_saved_reply.permission_query",
    "HD Customer": "helpdesk.helpdesk.doctype.hd_customer.hd_customer.permission_query",
}


has_permission = {
    "HD Agent": "helpdesk.helpdesk.doctype.hd_agent.hd_agent.has_permission",
    "HD Ticket": "helpdesk.helpdesk.doctype.hd_ticket.hd_ticket.has_permission",
    "HD Saved Reply": "helpdesk.helpdesk.doctype.hd_saved_reply.hd_saved_reply.has_permission",
    "HD Customer": "helpdesk.helpdesk.doctype.hd_customer.hd_customer.has_permission",
    "Comment": "helpdesk.extends.comment.has_permission",
}

override_whitelisted_methods = {
    "frappe.realtime.has_permission": "helpdesk.overrides.realtime.has_permission",
    "frappe.realtime.can_subscribe_doc": "helpdesk.overrides.realtime.can_subscribe_doc",
    "frappe_comment_xt.overrides.whitelist.comment.get_all_replies": "helpdesk.extends.comment.get_all_replies",
}


notification_skip_email_types = [
    "Reaction",
    "Ticket Reopened",
]


# DocType Class
# ---------------
# Override standard doctype classes
override_doctype_class = {
    "Email Account": "helpdesk.overrides.email_account.CustomEmailAccount",
    "Assignment Rule": "helpdesk.overrides.assignment_rule.HelpdeskAssignmentRule",
    "User Invitation": "helpdesk.overrides.user_invitation.HelpdeskUserInvitation",
}

ignore_links_on_delete = [
    "HD Notification",
    "HD Ticket Comment",
]

# setup wizard
# setup_wizard_requires = "assets/helpdesk/js/setup_wizard.js"
# setup_wizard_stages = "helpdesk.setup.setup_wizard.get_setup_stages"
setup_wizard_complete = "helpdesk.setup.setup_wizard.setup_complete"


# Testing
# ---------------

before_tests = "helpdesk.test_utils.before_tests"
auth_hooks = ["helpdesk.auth.authenticate"]

before_request = ["helpdesk.issue_migration.navigation.redirect_issue"]
after_request = ["helpdesk.extends.comment.filter_desk_notes"]
final_has_permission = {
	"HD Ticket": "helpdesk.issue_migration.access.visible",
	"File": "helpdesk.issue_migration.access.file_visible",
}
final_permission_query_conditions = {
	"HD Ticket": "helpdesk.issue_migration.access.conditions",
	"File": "helpdesk.issue_migration.access.file_conditions",
}
hd_ticket_project_context = ["helpdesk.issue_migration.project.context"]
hd_ticket_timesheet_reminder = ["helpdesk.issue_migration.project.timesheet_reminder"]
hd_inbound_reference = ["helpdesk.issue_migration.inbound.route"]
hd_inbound_duplicate = ["helpdesk.issue_migration.inbound.check_delivery"]
hd_inbound_inbox = ["helpdesk.issue_migration.intake.check_inbox"]
hd_inbound_paused = ["helpdesk.issue_migration.intake.paused"]
hd_inbound_batch = ["helpdesk.issue_migration.receipts.stage"]
hd_inbound_capture = ["helpdesk.issue_migration.receipts.capture"]
hd_inbound_receipt = ["helpdesk.issue_migration.receipts.process"]
hd_inbound_create_ticket = ["helpdesk.issue_migration.intake.create_from_email"]
hd_portal_edit = ["helpdesk.issue_migration.portal_edit.describe"]
hd_internal_ticket = ["helpdesk.issue_migration.internal.protect"]
hd_internal_details = ["helpdesk.issue_migration.internal.describe"]
hd_split_ticket = ["helpdesk.issue_migration.split.perform"]
hd_daily_close = ["helpdesk.issue_migration.deadlines.close_replied"]
hd_managed_closure = ["helpdesk.issue_migration.lifecycle.tracked"]
hd_ticket_preserve_deadlines = ["helpdesk.issue_migration.lifecycle.preserve_deadlines"]
hd_ticket_transferred_shares = ["helpdesk.issue_migration.access.shared_tickets"]
scheduler_events["hourly"] = [
    "helpdesk.issue_migration.project.refresh_deadlines",
    "helpdesk.issue_migration.git.drain_deferred",
]

extend_bootinfo = "helpdesk.issue_migration.metrics.extend_bootinfo"
app_include_js = [
    "/assets/helpdesk/js/issue_migration/task.js",
    "/assets/helpdesk/js/issue_migration/project_metrics.js",
]
doctype_js = {
    "Issue": "public/js/issue_migration/issue.js",
    "Task": "public/js/issue_migration/virtual_task.js",
}

doc_events.update({
    "Issue": {
        "before_validate": "helpdesk.issue_migration.lifecycle.guard_source",
        "before_rename": "helpdesk.issue_migration.lifecycle.guard_source_rename",
        "on_trash": "helpdesk.issue_migration.lifecycle.guard_source",
    },
    "HD Ticket": {
        "before_insert": "helpdesk.issue_migration.portal.before_insert",
        "on_update": "helpdesk.issue_migration.project.refresh_ticket",
        "before_save": "helpdesk.issue_migration.lifecycle.validate_ticket",
        "on_trash": "helpdesk.issue_migration.lifecycle.guard_delete",
    },
    "ToDo": {
        "on_update": "helpdesk.issue_migration.assignment.sync",
        "after_delete": "helpdesk.issue_migration.assignment.sync",
    },
})
_guard_related = "helpdesk.issue_migration.lifecycle.guard_related"
for _doctype in ("Communication", "File", "ToDo", "Comment", "DocShare"):
    _events = doc_events.setdefault(_doctype, {})
    for _event in ("before_validate", "on_trash"):
        _handler = _events.get(_event)
        _events[_event] = [_guard_related, _handler] if _handler else _guard_related

override_whitelisted_methods["get_project_metrics"] = "helpdesk.issue_migration.metrics.project_metrics"

dinext_git_issue_summary_providers = ["helpdesk.issue_migration.git.record_projection"]
dinext_git_ticket_context = ["helpdesk.issue_migration.git.native_context"]

# These events are scoped by the migration journals. Legacy tasks retain their native handlers.
_issue_task = "helpdesk.issue_migration.virtual_task."
doc_events["HD Ticket"]["validate"] = _issue_task + "validate_project_link"
doc_events["HD Ticket"]["after_insert"] = _issue_task + "ticket_changed"
doc_events["HD Ticket"]["after_delete"] = _issue_task + "delete_native_task"
doc_events["HD Ticket"]["on_update"] = [
    doc_events["HD Ticket"]["on_update"], _issue_task + "ticket_changed",
]
doc_events["Task"] = {
    "before_validate": _issue_task + "protect_task_link",
    "before_save": _issue_task + "before_task_save",
    "on_change": _issue_task + "after_task_change",
    "on_trash": _issue_task + "unlink_native_ticket",
    "after_delete": _issue_task + "delete_native_ticket",
}
doc_events["ToDo"]["on_update"] = [
    doc_events["ToDo"]["on_update"], _issue_task + "dispatch_mirror",
]
doc_events["DocShare"]["on_update"] = [
    "helpdesk.integrations.erpnext.doc_share.on_update", _issue_task + "dispatch_mirror",
]
doc_events["DocShare"]["after_insert"] = [
    "helpdesk.integrations.erpnext.doc_share.after_insert", _issue_task + "dispatch_mirror",
]
doc_events["DocShare"]["after_delete"] = _issue_task + "dispatch_mirror"
doc_events["Tag Link"] = {"after_insert": _issue_task + "dispatch_mirror"}
dinext_gantt_mirror_target_providers = [_issue_task + "mirror_target"]

override_whitelisted_methods.update({
    "frappe.automation.doctype.assignment_rule.assignment_rule.bulk_apply":
        "helpdesk.issue_migration.rotation.bulk_apply",
    "dinext_project_tasks_gantt.api.get_children": "helpdesk.issue_migration.gantt.get_children",
    "dinext_common.dinext_dashboard.api.get_dashboard": "helpdesk.issue_migration.dashboard.get_dashboard",
    "dinext_common.dinext_dashboard.api.preview_widget": "helpdesk.issue_migration.dashboard.preview_widget",
    "dinext_git.api.development_panel.get_panel": "helpdesk.issue_migration.git.get_panel",
    "dinext_git.api.gitlab_branches.options": "helpdesk.issue_migration.git.options",
    "dinext_git.api.gitlab_branches.preview": "helpdesk.issue_migration.git.preview",
    "dinext_git.api.gitlab_branches.create": "helpdesk.issue_migration.git.create",
})

dinext_timesheet_assignment_providers = ["helpdesk.issue_migration.timesheet.provider"]
