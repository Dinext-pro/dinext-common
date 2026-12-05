"""Runtime data providers for the Dinext Desk Workspace hubs."""

from __future__ import annotations

from urllib.parse import quote, urlparse

import frappe
from frappe import _

from dinext_common.setup.hub_catalog import (
	DEFAULT_SECTION_CARD_COLUMNS,
	DEFAULT_SECTION_LIST_LIMIT,
	DINEXT_HUB_SETTINGS,
	SETTINGS_HUB_SETTINGS,
)
from dinext_common.workspace_hub_lists import (
	build_section_personal_lists,
	get_section_card_columns,
	get_section_limits,
	merge_doctype_contributions,
)
from dinext_common.workspace_hub_models import WorkspaceHubResponse

DEFAULT_PAGE_LIST_LIMIT = 5


def _empty_hub_payload() -> WorkspaceHubResponse:
	return {
		"show_frequent_pages": False,
		"show_recent_pages": False,
		"page_list_limit": DEFAULT_PAGE_LIST_LIMIT,
		"sections": [],
	}

SETTINGS_CHILDREN = (
	("Users", "Manage users, roles, and permissions.", "users"),
	("Tools", "Import, export, automation, notifications, and data maintenance.", "tool"),
	("Integrations", "External services, authentication, and integration settings.", "integration"),
	("Build", "Configure DocTypes, reports, scripts, print formats, and system logs.", "setting-gear"),
	("Website", "Website pages, portal, themes, and public site settings.", "website"),
)
SETTINGS_CONFIGURATION = (
	(
		"System Settings",
		"Site-wide language, date formats, session, and system flags.",
		"setting",
	),
	(
		"Session Default Settings",
		"Default values applied to new Desk sessions.",
		"users",
	),
	(
		"Document Naming Settings",
		"Naming series and document name generation.",
		"rename",
	),
	(
		"Log Settings",
		"Retention and cleanup for system logs.",
		"file",
	),
	(
		"Global Search Settings",
		"Which DocTypes appear in global search.",
		"search",
	),
)


def default_settings_hub_items() -> list[dict]:
	"""Default catalog rows for the Settings hub record."""
	items = []
	for label, description, icon in SETTINGS_CHILDREN:
		items.append(
			{
				"section": "Workspaces",
				"element_type": "Workspace",
				"target": label,
				"label": label,
				"description": description,
				"icon": icon,
				"enabled": 1,
			}
		)
	for doctype, description, icon in SETTINGS_CONFIGURATION:
		items.append(
			{
				"section": "Configuration",
				"element_type": "DocType",
				"target": doctype,
				"label": doctype,
				"description": description,
				"icon": icon,
				"enabled": 1,
			}
		)
	return items


@frappe.whitelist()
def get_dinext_hub() -> dict:
	"""Return the current user's configured and accessible Dinext hub cards and lists."""
	return get_workspace_hub(DINEXT_HUB_SETTINGS)


@frappe.whitelist()
def get_settings_hub() -> dict:
	"""Return Settings Workspace navigation for authorised administrators only."""
	return get_workspace_hub(SETTINGS_HUB_SETTINGS)


@frappe.whitelist()
def get_workspace_hub(settings_name: str | None = None) -> dict:
	"""Return hub cards and lists for one named Dinext Workspace Settings record."""
	settings_name = (
		settings_name or frappe.form_dict.get("settings_name") or ""
	).strip() or DINEXT_HUB_SETTINGS
	from dinext_common.infosec.workspace import WORKSPACE, can_open_workspace, hub_item_route

	if not frappe.db.exists("DocType", "Dinext Workspace Settings"):
		return _empty_hub_payload()
	catalog = frappe.db.exists("Dinext Workspace Settings", settings_name)
	security_hub = (catalog or settings_name) == WORKSPACE
	if security_hub and not can_open_workspace():
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if not catalog:
		return _empty_hub_payload()

	settings = frappe.get_cached_doc("Dinext Workspace Settings", catalog)
	_assert_record_access(settings)

	get_route = hub_item_route if security_hub else _get_route
	section_cards: dict[str, list] = {}
	for item in settings.items:
		if not item.enabled or not _has_required_role(item.required_role):
			continue

		route = get_route(item.element_type, item.target)
		if not route:
			continue

		section_cards.setdefault(item.section, []).append(
			{
				"label": _(item.label),
				"description": _(item.description or ""),
				"icon": getattr(item, "icon", None) or "",
				"route": route,
			}
		)

	section_limits = get_section_limits(settings)
	section_columns = get_section_card_columns(settings)
	configs_by_section: dict[str, list] = {}
	for (_section, _doctype), config in merge_doctype_contributions(settings).items():
		configs_by_section.setdefault(config["section"], []).append(config)

	section_lists: dict[str, dict] = {}
	for section_name, configs in configs_by_section.items():
		limit = section_limits.get(section_name, DEFAULT_SECTION_LIST_LIMIT)
		lists = build_section_personal_lists(section_name, configs, limit=limit)
		if lists:
			section_lists[section_name] = lists

	section_names = list(dict.fromkeys([*section_cards.keys(), *section_lists.keys()]))
	sections = []
	for section in section_names:
		cards = section_cards.get(section) or []
		lists = section_lists.get(section)
		if not cards and not lists:
			continue
		sections.append(
			{
				"label": _(section),
				"section_key": section,
				"items": cards,
				"lists": lists,
				"list_limit": section_limits.get(section, DEFAULT_SECTION_LIST_LIMIT),
				"card_columns": section_columns.get(section, DEFAULT_SECTION_CARD_COLUMNS),
			}
		)

	return {
		"show_frequent_pages": bool(
			settings.get("show_frequent_pages") if settings.meta.has_field("show_frequent_pages") else 1
		),
		"show_recent_pages": bool(
			settings.get("show_recent_pages") if settings.meta.has_field("show_recent_pages") else 1
		),
		"page_list_limit": DEFAULT_PAGE_LIST_LIMIT,
		"sections": sections,
	}


def _assert_record_access(settings) -> None:
	roles = {row.role for row in (settings.get("roles") or []) if getattr(row, "role", None)}
	if roles and not roles.intersection(frappe.get_roles()):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _has_required_role(required_role: str | None) -> bool:
	return not required_role or required_role in frappe.get_roles()


def _get_route(element_type: str, target: str) -> str | None:
	if not target:
		return None

	if element_type == "Workspace":
		return _get_workspace_route(target)

	if element_type == "DocType":
		return _get_desk_route("DocType", target)

	if element_type == "Report":
		return _get_desk_route("Report", target, "query-report")

	if element_type == "Page":
		return _get_desk_route("Page", target)

	if element_type == "URL":
		return _get_safe_url(target)

	return None


def _get_workspace_route(target: str) -> str | None:
	if not frappe.db.exists("Workspace", target):
		return None

	workspace = frappe.get_doc("Workspace", target)
	if workspace.is_hidden or not frappe.has_permission("Workspace", "read", workspace):
		return None

	return _desk_route(target)


def _get_desk_route(doctype: str, target: str, route_prefix: str | None = None) -> str | None:
	if not frappe.db.exists(doctype, target) or not frappe.has_permission(doctype, "read", target):
		return None

	return _desk_route(target, route_prefix)


def _desk_route(target: str, route_prefix: str | None = None) -> str:
	if route_prefix == "query-report":
		return f"/app/query-report/{quote(target, safe='')}"
	slug = frappe.scrub(target).replace("_", "-")
	return f"/app/{route_prefix}/{slug}" if route_prefix else f"/app/{slug}"


def _get_safe_url(target: str) -> str | None:
	parsed = urlparse(target)
	if parsed.scheme in {"http", "https"} or (not parsed.scheme and target.startswith("/")):
		return target
	return None
