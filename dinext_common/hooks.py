from dinext_common.dinext_common.doctype.workflow_deadline_delivery.workflow_deadline_delivery import (
	DEFAULT_RETENTION_DAYS as _deadline_delivery_retention_days,
)
from dinext_common.workflow_approval.request_receipts import DEFAULT_RETENTION_DAYS as _receipt_retention_days

app_name = "dinext_common"
app_title = "Dinext Common"
app_publisher = "Dinext"
app_description = "Dinext Common"
app_email = "info@dinext.ru"
app_license = "GNU General Public License (v3)"
app_logo_url  = "/assets/dinext_common/images/DI_SQ_NBG.png"
app_icon = "/assets/dinext_common/images/DINEXT_FAVICON.ico"

website_context = {
	"favicon": "/assets/dinext_common/images/DINEXT_FAVICON.ico",
	"splash_image": "/assets/dinext_common/images/DI_SQ_NBG.png",
}

fixtures = [
    {"doctype": "Property Setter", "filters": [["name", "in", ["Workflow Document State-next_action_email_template-depends_on", "Workflow Document State-main-field_order"]]]},
    {"doctype": "Notification Type", "filters": [["name", "=", "Workflow"]]},
    {
        "doctype": "Workflow State",
        "filters": [["name", "in", ["Draft", "Editing", "Pending Approval", "Approved", "Rejected"]]],
    },
    {
        "doctype": "Workflow Action Master",
        "filters": [["name", "in", ["Submit for Approval", "Approve", "Reject", "Stop Workflow", "Edit"]]],
    },
    "Website Settings",
    "Navbar Settings",
    "Data Cleanup Rules",
    {
        "doctype": "Holiday List",
        "filters": [
            ["name", "in", ["Праздники и выходные РФ"]]
        ]
    },
    {
        "doctype": "Web Page",
        "filters": [
            ["module", "in", ["Dinext Common"]],
        ]
    },
    {
        "doctype": "Client Script",
        "filters": [
            ["module", "=", "Dinext Common"]
        ]
    },
    {
        "doctype": "Server Script",
        "filters": [
            ["module", "=", "Dinext Common"],
            ["name", "not in", [
                "IssueAssignUserGroup",
                "Get my approved WT",
                "Get my working WT V2",
                "Workflow Task Processing",
                "Workflow Task Processing After Save V2",
            ]],
        ]
    },
    {
        "doctype": "Custom Field",
        "filters": [
            ["module", "in", ["Dinext Common"]]
        ]
    },
    {
        "doctype": "Email Template",
        "filters": [
            ["name", "in", [
                "Dinext Workflow Action",
                "Dinext Workflow Correction",
                "Dinext Workflow Digest",
                "Dinext Workflow Deadline Digest",
            ]]
        ]
    },
]
''' '''
# Apps
# ------------------

required_apps = ["erpnext"]

# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "dinext_common",
		"logo": "/assets/dinext_common/images/DI_SQ_NBG.png",
		"title": "Dinext",
		"route": "/app/dinext",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
app_include_css = [
    "/assets/dinext_common/css/common.css?v=6704446f0a",
    "/assets/dinext_common/css/workspace_sidebar_hover.css?v=45c0527a",
    "/assets/dinext_common/css/dinext-tour.css",
    "/assets/dinext_common/css/workflow_approval.css?v=20261128-1",
]
app_include_js = [
    "/assets/dinext_common/js/workspace_slug_redirects.js",
    "/assets/dinext_common/js/breadcrumbs_update.js?v=single-skip-1",
    "/assets/dinext_common/js/listview_resize.js",
    "/assets/dinext_common/js/dinext-tour.js",
    "/assets/dinext_common/js/dinext-desk.js",
    "/assets/dinext_common/js/dashboard_filters_fix.js?v=20261212-2",
    "/assets/dinext_common/js/workspace_sidebar_hover.js",
    "/assets/dinext_common/js/dashboard_workspace.js?v=20261220-1",
    "/assets/dinext_common/js/workflow_scenarios.js?v=20261210-1",
    "/assets/dinext_common/js/workflow_approval.js?v=20261212-4",
    "/assets/dinext_common/js/infosec-form-audit.js",
    "/assets/dinext_common/js/infosec-report-pdf.js",
    "dinext-privacy-consents.bundle.js",
]

# Expose site_config flags to Desk bootinfo
extend_bootinfo = [
	"dinext_common.boot.extend_bootinfo",
	"dinext_common.infosec.access_events.boot_protected_forms",
	"dinext_common.infosec.personal_data.add_navbar_item",
]
boot_session = ["dinext_common.apps.configure_boot_app_filter"]
update_website_context = [
	"dinext_common.apps.update_website_context",
	"dinext_common.infosec.privacy_consent.account_menu",
	"dinext_common.infosec.privacy_access.website_context",
]

# include js, css files in header of web template
web_include_css = ["/assets/dinext_common/css/public_auth_header.css"]
# web_include_js = "/assets/dinext_common/js/dinext_common.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "dinext_common/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
	"Global Search Settings": "public/js/global_search_settings.js",
	"Workspace": "public/js/dashboard_workspace_form.js",
	"Workflow": ["public/js/workflow_scenario_settings.js", "public/js/workflow_fingerprint_settings.js", "public/js/workflow_email_settings.js", "public/js/workflow_deadlines.js", "public/js/workflow_candidate_settings.js"],
	"Project": "public/js/sticky-datatable.js",
	"Workflow Action": "public/js/workflow_action_desk.js",
}
doctype_list_js = {
	"Workflow Action": "public/js/workflow_action_list.js",
}
# doctype_tree_js = {"Task" : "public/js/frappe-gantt.umd.js"}
doctype_calendar_js = {"Leave Application": "public/js/portal/leave_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "dinext_common/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "dinext_common.utils.jinja_methods",
# 	"filters": "dinext_common.utils.jinja_filters"
# }

# Installation
# ------------

before_install = "dinext_common.install.before_install"
after_install = "dinext_common.install.after_install"
setup_wizard_complete = "dinext_common.portal.welcome_article.complete_setup"
after_sync = [
	"dinext_common.infosec.privacy_export.install_request_fields",
	"dinext_common.infosec.privacy_access.install_file_field",
	"dinext_common.infosec.integration.provision",
	"dinext_common.portal.company_workspace.prepare_workspace",
	"dinext_common.dinext_dashboard.migration.install",
	"dinext_common.portal.attendance.ensure_default_workspaces",
	"dinext_common.workflow_approval.metadata.ensure_workflow_candidate_fields",
	"dinext_common.workflow_approval.migration.retire_legacy_script_apis",
	"dinext_common.workflow_approval.email_preferences.migrate_preferences",
	"dinext_common.workflow_approval.request_receipts.register_log_settings",
	"dinext_common.dinext_common.doctype.workflow_deadline_delivery.workflow_deadline_delivery.register_log_settings",
	"dinext_common.portal.news_setup.ensure_defaults",
]
before_migrate = [
	"dinext_common.dinext_dashboard.upgrade.preflight",
	"dinext_common.dinext_dashboard.migration.detach",
	"dinext_common.portal.cabinets.migration.migrate_legacy_workspaces",
	"dinext_common.workflow_approval.scenarios.compat.initialize",
	"dinext_common.workflow_approval.scenarios.metadata.ensure_fields",
	"dinext_common.workflow_approval.metadata.ensure_workflow_candidate_fields",
	"dinext_common.workflow_approval.scenarios.migration.assign_selection_orders",
	"dinext_common.workflow_approval.localization.guard_label_migration",
]
after_migrate = [
	"dinext_common.workflow_approval.migration.retire_legacy_script_apis",
	"dinext_common.workflow_approval.permissions.sanitize_restricted_task_titles",
	"dinext_common.workflow_approval.request_receipts.register_log_settings",
	"dinext_common.dinext_common.doctype.workflow_deadline_delivery.workflow_deadline_delivery.register_log_settings",
	"dinext_common.workflow_approval.scenarios.migration.execute",
	"dinext_common.workflow_approval.deadlines.metadata.ensure_metadata",
	"dinext_common.workflow_approval.email_preferences.ensure_type",
	"dinext_common.workflow_approval.email_metadata.ensure_workflow_email_fields",
	"dinext_common.workflow_approval.email_migration.ensure_email_profiles",
	"dinext_common.workflow_approval.metadata.ensure_workflow_fingerprint_fields",
	"dinext_common.changelog_feed.on_after_migrate",
	"dinext_common.setup.workspace.configure_workspace_menu",
	"dinext_common.apps.ensure_default_apps",
	"dinext_common.workflow_approval.metadata.ensure_transition_identity",
	"dinext_common.workflow_approval.localization.migrate_workflow_labels",
	"dinext_common.workflow_approval.metadata.ensure_workflow_approval_desk_records",
	"dinext_common.infosec.privacy_export.install_request_fields",
	"dinext_common.infosec.privacy_access.install_file_field",
	"dinext_common.infosec.integration.provision",
	"dinext_common.portal.news_setup.ensure_defaults",
	"dinext_common.portal.company_workspace.prepare_workspace",
	"dinext_common.dinext_dashboard.migration.install",
	"dinext_common.portal.attendance.ensure_default_workspaces",
]

# Uninstallation
# ------------

# before_uninstall = "dinext_common.uninstall.before_uninstall"
# after_uninstall = "dinext_common.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "dinext_common.utils.before_app_install"
# after_app_install = "dinext_common.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "dinext_common.utils.before_app_uninstall"
# after_app_uninstall = "dinext_common.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "dinext_common.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
permission_query_conditions = {
	"Number Card": "dinext_common.workflow_approval.permissions.get_approval_number_card_query_conditions",
	"Workflow Action": "dinext_common.workflow_approval.permissions.get_workflow_action_permission_query_conditions",
	"Workflow Process": "dinext_common.workflow_approval.scenarios.records.process_query_conditions",
	"Workflow Document Context": "dinext_common.workflow_approval.scenarios.records.context_query_conditions",
	"Workflow Task": "dinext_common.workflow_approval.permissions.get_workflow_task_permission_query_conditions",
}

has_permission = {
	"Prepared Report": "dinext_common.workflow_approval.report_access.has_prepared_report_permission",
	"File": "dinext_common.workflow_approval.report_access.has_report_attachment_permission",
	"Workflow Action": "dinext_common.workflow_approval.permissions.has_workflow_action_permission_fallback",
	"Workflow Process": "dinext_common.workflow_approval.scenarios.records.has_record_permission",
	"Workflow Document Context": "dinext_common.workflow_approval.scenarios.records.has_record_permission",
	"Workflow Task": "dinext_common.workflow_approval.permissions.has_workflow_task_permission",
	"Number Card": "dinext_common.workflow_approval.permissions.has_public_number_card_permission",
	"Dashboard Chart": "dinext_common.workflow_approval.dashboard.has_approval_chart_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

override_doctype_class = {
	"Website Theme": "dinext_common.overrides.website_theme.DinextWebsiteTheme",
	"Auto Email Report": "dinext_common.infosec.report_access.AuditAutoEmailReport",
	"User": "dinext_common.infosec.admin_events.AuditUser",
	"Role Profile": "dinext_common.infosec.role_conflicts.ProtectedRoleProfile",
	"LDAP Settings": "dinext_common.infosec.role_conflicts.ProtectedLDAPSettings",
	"Personal Data Download Request": "dinext_common.infosec.privacy_export.SubjectDataRequest",
	"File": "dinext_common.infosec.report_access.AuditReportAttachment",
	"Email Queue": "dinext_common.workflow_approval.email_queue.DinextWorkflowEmailQueue",
	"Submission Queue": "dinext_common.workflow_approval.queued_submission.DinextSubmissionQueue",
	"Workflow": "dinext_common.workflow_approval.scenarios.workflow.DinextWorkflow",
	"Scheduled Job Type": "dinext_common.overrides.scheduled_job_type.DinextScheduledJobType",
	"Company": "dinext_common.setup.company.DinextCompany",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Activity Log": {"after_insert": "dinext_common.infosec.auth_events.activity_log_inserted"},
	"File": {
		"after_insert": "dinext_common.infosec.output_events.capture_generated_file",
		"before_validate": "dinext_common.portal.news_cover.validate_file",
	},
	"Personal Data Source": {
		"validate": "dinext_common.infosec.privacy_access.validate_source",
		"on_update": "dinext_common.infosec.privacy_access.invalidate_resources",
		"after_delete": "dinext_common.infosec.privacy_access.invalidate_resources",
	},
	"Web Form": {
		"on_update": "dinext_common.infosec.privacy_access.invalidate_resources",
		"after_delete": "dinext_common.infosec.privacy_access.invalidate_resources",
		"after_rename": "dinext_common.infosec.privacy_access.invalidate_resources",
	},
	"DocType": {
		"before_save": "dinext_common.infosec.admin_events.audit_standard_permissions",
		"before_import": "dinext_common.infosec.identity.prepare_definition_import",
		"before_reload": "dinext_common.infosec.identity.remember_definition_reload",
		"after_insert": "dinext_common.infosec.identity.finish_definition_reload",
	},
	"Report": {"validate": [
		"dinext_common.workflow_approval.report_access.require_live_workflow_report",
		"dinext_common.infosec.report_access.require_live_report",
	]},
	"Prepared Report": {"before_insert": [
		"dinext_common.workflow_approval.report_access.stop_prepared_workflow_result",
		"dinext_common.infosec.report_access.reject_prepared_result",
	]},
	"DocShare": {"validate": "dinext_common.workflow_approval.permissions.validate_workflow_docshare"},
	"Auto Email Report": {"validate": "dinext_common.infosec.report_access.reject_automatic_email"},
	"Dashboard Chart": {"validate": "dinext_common.infosec.report_access.reject_aggregate"},
	"Number Card": {"validate": [
		"dinext_common.workflow_approval.permissions.set_monitoring_card_visibility",
		"dinext_common.infosec.report_access.reject_aggregate",
	]},
	"Property Setter": {
		"on_update": "dinext_common.workflow_approval.permissions.sanitize_tasks_after_title_permission_change",
	},
	"Workflow Action": {
		"on_change": "dinext_common.workflow_approval.projections.persist_delivery_snapshot",
	},
	"Workspace": {
		"onload": "dinext_common.dinext_dashboard.providers.snapshot.workspace_onload",
		"before_save": "dinext_common.setup.workspace.preserve_approval_control_blocks",
		"on_trash": "dinext_common.dinext_dashboard.layouts.cleanup_workspace",
		"after_rename": "dinext_common.dinext_dashboard.layouts.rename_workspace",
	},
	"User": {
		"after_rename": [
			"dinext_common.infosec.admin_events.document_renamed",
			"dinext_common.dinext_dashboard.layouts.rename_user",
		],
		"after_delete": "dinext_common.dinext_dashboard.layouts.cleanup_user",
		"after_insert": [
			"dinext_common.setup.workspace.set_default_workspace_for_new_user",
			"dinext_common.apps.set_default_app_for_new_user",
		],
	},
	"Email Template": {"before_import": "dinext_common.workflow_approval.email_import.preserve_email_template"},
	"Workflow": {
		"before_import": [
			"dinext_common.workflow_approval.scenarios.metadata.preserve_fixture_settings",
			"dinext_common.workflow_approval.exclusions.preserve_fixture_exclusions",
			"dinext_common.workflow_approval.localization.preserve_fixture_transition_ids",
			"dinext_common.workflow_approval.metadata.preserve_fixture_candidate_settings",
			"dinext_common.workflow_approval.deadlines.fixtures.preserve_deadline_settings",
			"dinext_common.workflow_approval.email_import.preserve_workflow_email_settings",
		],
		"validate": [
			"dinext_common.workflow_approval.metadata.validate_workflow_doc",
		],
	},
	"*": {
		"before_validate": ["dinext_common.workflow_approval.scenarios.service.prepare_source"],
		"onload": ["dinext_common.workflow_approval.scenarios.api.onload"],
		"validate": ["dinext_common.workflow_approval.lifecycle.validate_source"],
		"after_insert": ["dinext_common.workflow_approval.lifecycle.after_source_insert"],
		"on_update": [
			"dinext_common.workflow_approval.lifecycle.on_source_update",
			"dinext_common.workflow_approval.scenarios.compat.native_submission_completed",
			"dinext_common.infosec.access_events.record_document_mutation",
		],
		"on_update_after_submit": [
			"dinext_common.workflow_approval.lifecycle.on_source_update_after_submit",
			"dinext_common.workflow_approval.scenarios.compat.native_submission_completed",
			"dinext_common.infosec.access_events.record_document_mutation",
		],
		"on_cancel": [
			"dinext_common.workflow_approval.lifecycle.on_source_cancel",
			"dinext_common.infosec.access_events.record_document_mutation",
		],
		"on_trash": [
			"dinext_common.workflow_approval.lifecycle.on_source_trash",
			"dinext_common.infosec.deletion.preserve_before_delete",
		],
		"after_delete": [
			"dinext_common.infosec.deletion.persist_snapshot",
			"dinext_common.infosec.access_events.record_document_mutation",
			"dinext_common.infosec.identity.after_delete",
		],
		"before_rename": [
			"dinext_common.workflow_approval.scenarios.service.before_source_rename",
			"dinext_common.infosec.identity.before_rename",
		],
		"after_rename": [
			"dinext_common.infosec.identity.after_rename",
			"dinext_common.workflow_approval.scenarios.service.after_source_rename",
		],
	},
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"daily": [
		"dinext_common.changelog_feed.sync_dinext_news_feed",
	],
	"cron": {
		"* * * * *": [
			"dinext_common.portal.delivery.dispatch_due",
			"dinext_common.workflow_approval.deadlines.delivery.dispatch_due_deadlines",
			"dinext_common.workflow_approval.notifications.dispatch_due_notifications",
			"dinext_common.workflow_approval.finalization.repair_pending_finalizations",
			"dinext_common.infosec.rotation.maintain_audit",
			"dinext_common.infosec.auth_events.reconcile_login_intents",
		],
	},
}

# What's New consumer (publisher lives on docs / configured site)
get_changelog_feed = "dinext_common.changelog_feed.get_feed"

# Testing
# -------

# before_tests = "dinext_common.install.before_tests"

# Overriding Methods
# ------------------------------
#
dinext_settings_workspace_children = ["Corporate Portal"]

dinext_dashboard_providers = [
	"dinext_common.portal.settings_workspace.provider",
	"dinext_common.dinext_dashboard.registry.standard_pages",
	"dinext_common.portal.cabinets.registry.provider",
	"dinext_common.portal.editorial.provider",
	"dinext_common.portal.company_workspace.provider",
]
dinext_dashboard_target_access = [
	"dinext_common.infosec.workspace.dashboard_target_access",
	"dinext_common.portal.news_reports.report_access",
]

override_whitelisted_methods = {
	"frappe.utils.print_format.report_to_pdf": "dinext_common.infosec.output_events.report_to_pdf",
	"frappe.utils.print_format.download_multi_pdf": "dinext_common.infosec.output_events.download_multi_pdf",
	"frappe.utils.print_format.download_multi_pdf_async": "dinext_common.infosec.output_events.download_multi_pdf_async",
	"frappe.desk.doctype.dashboard_chart.dashboard_chart.get": "dinext_common.infosec.report_access.get_dashboard_chart",
	"frappe.desk.query_report.run": "dinext_common.infosec.report_access.run",
	"frappe.desk.query_report.get_script": "dinext_common.infosec.report_access.get_script",
	"frappe.desk.query_report.get_print_format_data": "dinext_common.infosec.report_access.get_print_format_data",
	"frappe.desk.query_report.export_query": "dinext_common.infosec.report_access.export_query",
	"frappe.core.page.permission_manager.permission_manager.add": "dinext_common.infosec.admin_events.add_permission",
	"frappe.core.page.permission_manager.permission_manager.update": "dinext_common.infosec.admin_events.update_permission",
	"frappe.core.page.permission_manager.permission_manager.remove": "dinext_common.infosec.admin_events.remove_permission",
	"frappe.core.page.permission_manager.permission_manager.reset": "dinext_common.infosec.admin_events.reset_permissions",
	"frappe.core.doctype.user_permission.user_permission.add_user_permissions": "dinext_common.infosec.admin_events.add_user_permissions",
	"frappe.core.doctype.user_permission.user_permission.clear_user_permissions": "dinext_common.infosec.admin_events.clear_user_permissions",
	"frappe.core.doctype.user.user.update_password": "dinext_common.infosec.admin_events.update_password",
	"frappe.integrations.doctype.ldap_settings.ldap_settings.login": "dinext_common.infosec.admin_events.login_via_directory",
	"frappe.integrations.doctype.ldap_settings.ldap_settings.reset_password": "dinext_common.infosec.admin_events.reset_directory_password",
	"frappe.desk.desktop.get_desktop_page": "dinext_common.infosec.workspace.get_desktop_page",
	"frappe.desk.desk_page.getpage": "dinext_common.infosec.workspace.get_operations_page",
	"frappe.desk.search.search_link": "dinext_common.workflow_approval.desk_access.search_link",
	"frappe.desk.search.search_widget": "dinext_common.workflow_approval.desk_access.search_widget",
	"frappe.desk.doctype.number_card.number_card.get_cards_for_user": (
		"dinext_common.workflow_approval.desk_access.get_cards_for_user"
	),
	"frappe.desk.reportview.get": "dinext_common.workflow_approval.task_list.get",
	"frappe.desk.form.load.getdoc": "dinext_common.infosec.report_access.get_report_document",
	"frappe.desk.form.load.getdoctype": "dinext_common.infosec.workspace.get_doctype_meta",
	"frappe.apps.get_apps": "dinext_common.apps.get_apps",
	"frappe.model.workflow.apply_workflow": (
		"dinext_common.workflow_approval.api.apply_workflow"
	),
	"frappe.model.workflow.bulk_workflow_approval": (
		"dinext_common.workflow_approval.api.bulk_workflow_approval"
	),
	"frappe.model.workflow.get_common_transition_actions": (
		"dinext_common.workflow_approval.api.get_common_transition_actions"
	),
	"frappe.model.workflow.get_transitions": (
		"dinext_common.workflow_approval.api.get_transitions"
	),
	"frappe.workflow.doctype.workflow_action.workflow_action.apply_action": (
		"dinext_common.workflow_approval.signed_links.apply_action"
	),
	"frappe.workflow.doctype.workflow_action.workflow_action.confirm_action": (
		"dinext_common.workflow_approval.signed_links.confirm_legacy_action"
	),
	"erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts.get_charts_for_country": (
		"dinext_common.setup.chart_of_accounts.get_charts_for_country"
	),
	"erpnext.accounts.utils.get_coa": "dinext_common.setup.chart_of_accounts.get_coa",
	"frappe.desk.desktop.get_workspace_sidebar_items": (
		"dinext_common.setup.workspace.get_workspace_sidebar_items"
	),
	"frappe.desk.doctype.kanban_board.kanban_board.get_kanban_boards": (
		"dinext_common.setup.workspace.get_optional_kanban_boards"
	),
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "dinext_common.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

ignore_links_on_delete = ["Workflow Task", "Workflow Process", "Workflow Document Context"]

# Request Events
# ----------------
# before_request = ["dinext_common.utils.before_request"]
# after_request = ["dinext_common.utils.after_request"]

# Job Events
# ----------
# before_job = ["dinext_common.utils.before_job"]
# after_job = ["dinext_common.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"dinext_common.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

default_log_clearing_doctypes = {
	"Workflow Request Receipt": _receipt_retention_days,
	"Workflow Deadline Delivery": _deadline_delivery_retention_days,
}


# Install compatibility once, with request/job-local document selection.
before_request = [
	"dinext_common.workflow_approval.scenarios.compat.initialize",
	"dinext_common.infosec.admin_events.install_native_adapters",
	"dinext_common.infosec.request_context.install_auth_adapters",
]
after_request = [
	"dinext_common.workflow_approval.scenarios.compat.cleanup",
	"dinext_common.infosec.integration.after_request",
	"dinext_common.infosec.report_access.set_private_response_headers",
	"dinext_common.infosec.privacy_consent.after_request",
	"dinext_common.infosec.privacy_export.audit_download_response",
]
before_job = [
	"dinext_common.workflow_approval.scenarios.compat.initialize",
	"dinext_common.infosec.admin_events.install_native_adapters",
	"dinext_common.infosec.privacy_access.guard_queued_print",
]
after_job = ["dinext_common.workflow_approval.scenarios.compat.cleanup"]
before_tests = "dinext_common.workflow_approval.scenarios.compat.initialize"

auth_hooks = [
	"dinext_common.infosec.report_access.guard_native_route",
	"dinext_common.infosec.report_access.guard_native_storage",
	"dinext_common.infosec.privacy_access.after_authentication",
	"dinext_common.infosec.access_events.after_authentication",
	"dinext_common.infosec.output_events.capture_request",
]
on_login = ["dinext_common.infosec.auth_events.before_login"]
on_session_creation = [
	"dinext_common.infosec.auth_events.session_created",
	"dinext_common.infosec.privacy_consent.prompt_after_login",
]
on_logout = ["dinext_common.infosec.auth_events.before_logout"]

information_security_adapters = {
	"archive": {"private_directory": "dinext_common.infosec.adapters.archive_to_directory"},
	"collector": {"https_collector": "dinext_common.infosec.adapters.send_to_collector"},
	"integrity": {"configured_files": "dinext_common.infosec.adapters.verify_components"},
}

for _doctype in ("Role", "Role Profile", "Has Role", "User Permission", "Custom DocPerm", "Custom Role", "System Settings"):
	doc_events.setdefault(_doctype, {}).update(
		on_update="dinext_common.infosec.admin_events.document_updated",
		after_delete="dinext_common.infosec.admin_events.document_deleted",
	)
for _doctype in ("Role", "Role Profile"):
	doc_events[_doctype]["after_rename"] = "dinext_common.infosec.admin_events.document_renamed"
doc_events["Role"]["before_validate"] = "dinext_common.infosec.admin_events.capture_role_disablement"
doc_events["Has Role"]["validate"] = "dinext_common.infosec.role_conflicts.validate_child_membership"

_audit_storage_doctypes = (
	"Application Audit Event",
	"Administrative Audit Event",
	"Audit Event Intake",
	"Audit Entity Identity",
	"Audit Journal Generation",
	"Audit Journal State",
	"Information Security Snapshot",
)
final_has_permission = {
	"Workflow Action": "dinext_common.workflow_approval.permissions.has_workflow_action_permission",
	"File": [
		"dinext_common.infosec.report_access.has_report_attachment_permission",
		"dinext_common.portal.news_cover.file_permission",
	],
	"Prepared Report": "dinext_common.infosec.report_access.has_prepared_report_permission",
	**{
		doctype: "dinext_common.infosec.report_access.deny_raw_document"
		for doctype in _audit_storage_doctypes
	},
}
final_permission_query_conditions = {
	doctype: "dinext_common.infosec.report_access.deny_raw_query"
	for doctype in _audit_storage_doctypes
}
final_permission_query_conditions["File"] = [
	"dinext_common.infosec.privacy_export.file_query_conditions",
	"dinext_common.portal.news_cover.file_query",
]
final_permission_query_conditions["Number Card"] = permission_query_conditions["Number Card"]
permission_query_conditions.update(final_permission_query_conditions)
for _doctype in _audit_storage_doctypes:
	has_permission[_doctype] = "dinext_common.infosec.report_access.deny_raw_document"
for _doctype in ("File", "Prepared Report"):
	_final = final_has_permission[_doctype]
	has_permission[_doctype] = [has_permission[_doctype], *(_final if isinstance(_final, list) else [_final])]

# Optional Desk portal features.
workflow_approval_candidate_sources = {"Corporate News": ["Corporate News Author"]}
workflow_approval_domain_handlers = {
	"Corporate News": {
		"resolve_approvers": "dinext_common.portal.news.resolve_approvers",
		"filter_native_transitions": "dinext_common.portal.news.filter_native_transitions",
	},
}

for _doctype, _document_handler, _list_handler in (
	("Corporate News", "news.article_permission", "news.article_query"),
	("Publication Rating", "news.rating_permission", "news.rating_query"),
	("Comment", "news_discussion.comment_permission", "news_discussion.comment_query"),
):
	_permission_handler = f"dinext_common.portal.{_document_handler}"
	_query_handler = f"dinext_common.portal.{_list_handler}"
	has_permission[_doctype] = _permission_handler
	final_has_permission[_doctype] = _permission_handler
	permission_query_conditions[_doctype] = _query_handler
	final_permission_query_conditions[_doctype] = _query_handler

final_has_permission["Workspace"] = "dinext_common.portal.editorial.workspace_permission"

override_doctype_class["Comment"] = "dinext_common.portal.news_discussion.NewsDiscussionComment"
override_whitelisted_methods.update({
	"frappe.desk.search.get_link_title": "dinext_common.portal.publication_catalog.get_link_title",
	"frappe.desk.desktop.get_workspace_sidebar_items": "dinext_common.portal.editorial.get_workspace_sidebar_items",
	"frappe.desk.desktop.get_desktop_page": "dinext_common.portal.editorial.get_desktop_page",
	"frappe.desk.form.load.getdoc": "dinext_common.portal.news_discussion.getdoc",
	"frappe.desk.form.load.get_docinfo": "dinext_common.portal.news_discussion.get_docinfo",
	"frappe_comment_xt.overrides.whitelist.comment.get_all_replies":
		"dinext_common.portal.news_discussion.get_all_replies",
})
for _doctype, _event, _handler in (
	("DocShare", "validate", "dinext_common.portal.news.prevent_feedback_sharing"),
	("Notification Log", "before_insert", "dinext_common.portal.news_discussion.validate_mention_delivery"),
):
	_events = doc_events.setdefault(_doctype, {})
	_handlers = _events.get(_event, [])
	_events[_event] = [*([_handlers] if isinstance(_handlers, str) else _handlers), _handler]

standard_queries = {"Publication Kind": "dinext_common.portal.publication_catalog.search_kinds"}

awesomebar_search = ["dinext_common.portal.search.awesomebar"]
override_whitelisted_methods["frappe.utils.global_search.search"] = "dinext_common.portal.desk_search.search_global"
app_include_js.append("dinext-global-search.bundle.js")
app_include_js.append("dinext-portal-announcement.bundle.js")
if isinstance(extend_bootinfo, str):
    extend_bootinfo = [extend_bootinfo]
extend_bootinfo.append("dinext_common.portal.desk_search.add_to_boot")
extend_bootinfo.append("dinext_common.portal.announcements.add_to_boot")
dinext_dashboard_target_access.append("dinext_common.portal.attendance.report_access")
extend_bootinfo.append("dinext_common.portal.attendance.add_to_boot")
app_include_js.append("/assets/dinext_common/js/desk_attendance.js")

_portal_document_events = doc_events.setdefault("*", {})
for _event, _handler in (
	("validate", "dinext_common.portal.announcements.validate_period"),
	("validate_share", "dinext_common.portal.announcements.prevent_sharing"),
):
	_handlers = _portal_document_events.get(_event, [])
	_portal_document_events[_event] = [*([_handlers] if isinstance(_handlers, str) else _handlers), _handler]
for _event in ("on_update", "after_delete", "on_cancel", "after_rename"):
    _handlers = _portal_document_events.get(_event, [])
    if isinstance(_handlers, str):
        _handlers = [_handlers]
    _portal_document_events[_event] = [
        *_handlers,
        "dinext_common.portal.announcements.on_source_change",
    ]

_staff_records = "dinext_common.portal.staff_records."
auth_hooks.append(_staff_records + "guard_certificate_download")
_staff_search = _staff_records + "portal_search"
portal_search_providers = [_staff_search]
portal_search_provider_info = [{
	"method": _staff_search,
	"label": "Staff directory and portal materials",
	"application": "dinext_common",
	"mode": "Full Text",
}]
for _doctype in ("Contact", "Document", "Event"):
	permission_query_conditions[_doctype] = _staff_records + _doctype.lower() + "_query_condition"
	has_permission[_doctype] = _staff_records + "document_permission"
	_events = doc_events.setdefault(_doctype, {})
	for _event in ("validate", "on_trash"):
		_events[_event] = _staff_records + "guard_storage"
for _doctype, _handler in (("DocShare", "guard_share"), ("File", "guard_file")):
	_events = doc_events.setdefault(_doctype, {})
	for _event in ("validate", "on_trash"):
		_handler_before = _events.get(_event, [])
		_events[_event] = [
			*([_handler_before] if isinstance(_handler_before, str) else _handler_before),
			_staff_records + _handler,
		]
for _file_permissions in (has_permission, final_has_permission):
	_file_permission = _file_permissions.get("File", [])
	_file_permissions["File"] = [
		*([_file_permission] if isinstance(_file_permission, str) else _file_permission),
		_staff_records + "certificate_file_permission",
	]
_leave_events = doc_events.setdefault("Leave Application", {})
for _event in ("on_submit", "before_cancel"):
	_handler_before = _leave_events.get(_event, [])
	_leave_events[_event] = [
		*([_handler_before] if isinstance(_handler_before, str) else _handler_before),
		_staff_records + "sync_leave_application",
	]
override_whitelisted_methods["frappe.desk.doctype.event.event.get_events"] = _staff_records + "calendar_events"

# Checklists are opt-in per document type. The form adapter loads the editor as needed.
app_include_js.append("/assets/dinext_common/js/checklist_form.js")
after_migrate.append("dinext_common.checklists.schema.after_migrate")
after_sync.append("dinext_common.checklists.schema.after_migrate")

checklist_excluded_doctypes = ["DocType", "Custom Field", "Property Setter", "Checklist Template", "Checklist Event"]
_checklist_events = doc_events.setdefault("*", {})
for _event, _handler in (
	("validate", "model.validate"),
	("before_update_after_submit", "model.validate"),
	("before_cancel", "model.validate"),
	("on_update", "events.record"),
	("on_update_after_submit", "events.record"),
	("after_rename", "events.rename"),
	("after_delete", "events.delete"),
):
	_handlers = _checklist_events.get(_event, [])
	_checklist_events[_event] = [
		*([_handlers] if isinstance(_handlers, str) else _handlers),
		"dinext_common.checklists." + _handler,
	]

# Opt-in absence planning. All decisions run through the existing Workflow Task engine.
workflow_approval_candidate_sources["Leave Application"] = ["Leave Applicant"]
workflow_approval_domain_handlers["Leave Application"] = {
	"resolve_approvers": "dinext_common.portal.leave.resolve_applicant",
	"recheck_transition_candidates": "dinext_common.portal.leave.recheck_applicant",
}
doc_events.setdefault("Employee", {}).setdefault("on_update", []).append(
	"dinext_common.portal.leave.refresh_approver"
)
doc_events.setdefault("Notification", {}).setdefault("on_update", []).append(
	"dinext_common.portal.leave.refresh_notice_period"
)
_leave_events["onload"] = "dinext_common.portal.leave.load_applicant_approver"
_leave_events["before_validate"] = "dinext_common.portal.leave.validate"
scheduler_events.setdefault("hourly", []).append("dinext_common.portal.leave.reconcile_pending")
dinext_dashboard_target_access.append("dinext_common.portal.cabinets.absences.report_access")
override_whitelisted_methods["hrms.hr.doctype.leave_application.leave_application.get_events"] = (
	"dinext_common.portal.cabinets.absences.get_events"
)
