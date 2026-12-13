"""Runtime data providers for the Dinext Desk Workspace hubs."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.desk.doctype.route_history.route_history import frequently_visited_links

from dinext_common.setup.hub_catalog import (
	DEFAULT_SECTION_CARD_COLUMNS,
	DEFAULT_SECTION_LIST_LIMIT,
	DINEXT_HUB_SETTINGS,
	SETTINGS_HUB_SETTINGS,
)
from dinext_common.workspace_hub_access import MAX_RECENT_ROUTES, HubAccess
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
def get_workspace_hub(
	settings_name: str | None = None, recent_routes: str | list | None = None
) -> WorkspaceHubResponse:
	"""Return hub cards and lists for one named Dinext Workspace Settings record."""
	from dinext_common.infosec.workspace import WORKSPACE, can_open_workspace

	form = getattr(frappe.local, "form_dict", None) or {}
	settings_name = (settings_name or form.get("settings_name") or "").strip() or DINEXT_HUB_SETTINGS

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

	access = HubAccess()
	section_cards: dict[str, list] = {}
	for item in settings.items:
		if not item.enabled or not _has_required_role(item.required_role):
			continue

		route = access.card_route(item.element_type, item.target)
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
		if lists and any(lists[key] for key in ("create_actions", "assigned", "liked", "attention")):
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

	payload: WorkspaceHubResponse = {
		"show_frequent_pages": bool(
			settings.get("show_frequent_pages") if settings.meta.has_field("show_frequent_pages") else 1
		),
		"show_recent_pages": bool(
			settings.get("show_recent_pages") if settings.meta.has_field("show_recent_pages") else 1
		),
		"page_list_limit": DEFAULT_PAGE_LIST_LIMIT,
		"sections": sections,
	}
	# Installed RPC adapters may forward only the original argument.
	if recent_routes is None:
		recent_routes = form.get("recent_routes")
	if recent_routes is not None:
		recent = _recent_candidates(recent_routes) if payload["show_recent_pages"] else []
		frequent = [row.route for row in frequently_visited_links()] if payload["show_frequent_pages"] else []
		limit = payload["page_list_limit"]
		payload["page_routes"] = {
			"recent": access.history_routes(recent, limit=limit),
			"frequent": access.history_routes(frequent, limit=limit),
		}
	return payload


def _recent_candidates(routes) -> list:
	try:
		routes = frappe.parse_json(routes)
	except ValueError:
		return []
	return routes[:MAX_RECENT_ROUTES] if isinstance(routes, list) else []


def _assert_record_access(settings) -> None:
	roles = {row.role for row in (settings.get("roles") or []) if getattr(row, "role", None)}
	if roles and not roles.intersection(frappe.get_roles()):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _has_required_role(required_role: str | None) -> bool:
	return not required_role or required_role in frappe.get_roles()
