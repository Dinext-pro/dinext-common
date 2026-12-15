# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

from dinext_common.changelog_feed import setup_dinext_news_feed
from dinext_common.apps import ensure_default_apps
from dinext_common.setup.workspace import configure_workspace_menu


def after_install() -> None:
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
	from dinext_common.portal.news_setup import ensure_defaults as ensure_news_defaults

	ensure_news_defaults()
