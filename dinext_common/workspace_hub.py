"""Compatibility RPCs for applications that register dashboard navigation."""

import frappe

from dinext_common.dinext_dashboard.providers.navigation import (
	DINEXT_HUB_SETTINGS,
	SETTINGS_HUB_SETTINGS,
	read,
)
from dinext_common.dinext_dashboard.providers.navigation import (
	SETTINGS_CHILDREN as SETTINGS_CHILDREN,
)
from dinext_common.dinext_dashboard.providers.navigation import (
	SETTINGS_CONFIGURATION as SETTINGS_CONFIGURATION,
)
from dinext_common.dinext_dashboard.providers.navigation import (
	default_settings_hub_items as default_settings_hub_items,
)
from dinext_common.workspace_hub_access import HubAccess as HubAccess
from dinext_common.workspace_hub_models import WorkspaceHubResponse


@frappe.whitelist()
def get_dinext_hub() -> dict:
	"""Return the current user's configured and accessible Dinext hub cards and lists."""
	return get_workspace_hub(DINEXT_HUB_SETTINGS)


@frappe.whitelist()
def get_settings_hub() -> dict:
	"""Return Settings Workspace navigation for authorised administrators only."""
	return get_workspace_hub(SETTINGS_HUB_SETTINGS)


@frappe.whitelist()
def get_workspace_hub(
	settings_name: str | None = None, recent_routes: str | list | None = None
) -> WorkspaceHubResponse:
	return read(settings_name, recent_routes)
