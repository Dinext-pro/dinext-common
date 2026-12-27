# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import frappe

from dinext_common.apps import ensure_default_apps
from dinext_common.changelog_feed import setup_dinext_news_feed
from dinext_common.setup.workspace import configure_workspace_menu


def before_install() -> None:
	frappe.flags.dinext_common_first_install = "dinext_common" not in frappe.get_installed_apps()


def after_install() -> None:
	if frappe.flags.pop("dinext_common_first_install", False):
		from dinext_common.checklists.schema import install_defaults

		install_defaults()
	from dinext_common.workflow_approval.scenarios.migration import execute as enable_workflow_scenarios
	enable_workflow_scenarios()
	from dinext_common.workflow_approval.deadlines.metadata import ensure_metadata
	from dinext_common.workflow_approval.email_preferences import ensure_type
	ensure_metadata()
	ensure_type()
	from dinext_common.workflow_approval.email_metadata import ensure_workflow_email_fields
	ensure_workflow_email_fields()
	from dinext_common.workflow_approval.metadata import ensure_workflow_fingerprint_fields

	ensure_workflow_fingerprint_fields()
	setup_dinext_news_feed()
	configure_workspace_menu()
	ensure_default_apps()


def check_portal_upgrade() -> None:
	"""Stop before Frappe searches for orphan DocTypes on an existing Portal site."""
	owner = frappe.db.get_value("Module Def", "Dinext Portal", "app_name")
	if not owner:
		return
	if owner == "dinext_portal" and "dinext_portal" in frappe.get_installed_apps(_ensure_on_bench=True):
		return
	frappe.throw(frappe._("Install the matching Dinext Portal app before migrating this site."))
