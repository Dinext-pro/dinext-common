"""Assemble installed application contributions independently of any viewer or database row."""

import hashlib
import json

import frappe
from frappe import _

from .. import layouts
from ..permissions import can_manage, with_roles
from ..registry import BUILTINS
from .access import MAX_RECENT_ROUTES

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


def settings_cards() -> list[dict]:
	"""Default cards on the Settings dashboard."""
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


def _recent_candidates(routes) -> list:
	try:
		routes = frappe.parse_json(routes)
	except ValueError:
		return []
	return routes[:MAX_RECENT_ROUTES] if isinstance(routes, list) else []


def stable(*parts):
	return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:20]


def card_id(page, card):
	return "card-" + stable(page, card.get("id") or [card["element_type"], card["target"]])


def definitions(page, contributions):
	"""Convert declarative cards and lists into the same widget IDs on every site."""
	sections, cards, lists, history = {}, {}, {}, {}
	for app, source in sorted(contributions, key=lambda pair: bool(pair[1].get("fallback"))):
		for kind in ("recent", "frequent"):
			if source.get(kind):
				history[kind] = {"kind": kind, "title": BUILTINS[kind], "w": 12, "limit": 5}
		for item in source.get("sections", ()):
			sections.setdefault(item["section"], item)
		for card in source.get("items", ()):
			key = card_id(page, card)
			if key in cards:
				frappe.throw(_("Duplicate dashboard definition {0}").format(key))
			cards[key] = (card.get("source_app") or app, card)
		for item in source.get("lists", ()):
			key = item["section"], item["document_type"]
			if source.get("fallback") and key in lists:
				continue
			lists.setdefault(key, []).append(item)

	result = dict(history)
	names = dict.fromkeys([c["section"] for _, c in cards.values()] + [k[0] for k in lists] + list(sections))
	for name in names:
		config = sections.get(name, {})
		parent = "section-" + stable(page, name)
		result[parent] = {
			"kind": "section",
			"title": name,
			"columns": config.get("card_columns") or 4,
			"w": config.get("w") or 12,
		}
		for key, (app, card) in cards.items():
			if card["section"] != name:
				continue
			result[key] = {
				"kind": "navigation",
				"parent": parent,
				"app": app,
				"target_type": card["element_type"],
				"target": card["target"],
				"title": card.get("label") or card["target"],
				"description": card.get("description") or "",
				"icon": card.get("icon") or "",
				"roles": [card["required_role"]] if card.get("required_role") else [],
				"disabled": not card.get("enabled", 1),
				"edit_layout": bool(card.get("edit_layout")),
			}
		groups = {}
		for (section, dt), rows in lists.items():
			if section != name:
				continue
			for item in rows:
				enabled = bool(item.get("enabled", 1))
				if item.get("show_quick_create"):
					key = "create-" + stable(parent, dt)
					result[key] = {
						"kind": "create",
						"parent": parent,
						"target": dt,
						"disabled": not enabled and result.get(key, {}).get("disabled", True),
					}
				for kind in ("attention", "assigned", "liked"):
					if not item.get("show_" + kind):
						continue
					raw = item.get("attention_filter" if kind == "attention" else "list_filter")
					filters = json.loads(raw) if isinstance(raw, str) and raw.strip() else raw or []
					if not isinstance(filters, list):
						frappe.throw(_("Invalid filters for {0}").format(dt))
					groups.setdefault(kind, []).append(
						{"doctype": dt, "filters": filters, "enabled": enabled}
					)
		for kind in ("attention", "assigned", "liked"):
			if kind in groups:
				result[kind + "-" + parent] = {
					"kind": kind,
					"parent": parent,
					"title": BUILTINS[kind],
					"limit": config.get("list_limit") or 5,
					"list_sources": groups[kind],
				}
	return result


def configured(page, registry, layout):
	"""Apply only differences captured from the site before upgrading."""
	rows = definitions(page, registry.sources.get(page, ()))
	migrated = layouts.navigation(layout)
	for key, values in migrated.get("widgets", {}).items():
		if key in rows or "kind" in values:
			rows[key] = {**rows.get(key, {}), **values}
	order = migrated.get("order", [])
	return {key: rows[key] for key in dict.fromkeys([*order, *rows]) if key in rows}


def navigation_widgets(page, registry, access, layout, *, edit=False):
	"""Check the source before exposing it anywhere, including linked copies and previews."""
	if not edit and not with_roles(layouts.navigation(layout).get("roles")):
		return
	changes = layouts.changes(layout)
	configured_rows = configured(page.name, registry, layout)
	for key, row in configured_rows.items():
		options = changes.get(key, {})
		roles = options.get("roles", row.get("roles"))
		disabled = options.get("disabled", row.get("disabled", False))
		if not edit and (disabled or not with_roles(roles)):
			continue
		item = {
			"id": key,
			"kind": row["kind"],
			"title": _(row.get("title") or ""),
			**{k: row[k] for k in ("parent", "columns", "w", "limit", "app") if k in row},
		}
		kind = row["kind"]
		if edit:
			item.update(roles=row.get("roles", []), disabled=bool(row.get("disabled")))
		if kind == "section":
			item["data"] = {"section": row["title"]}
		elif kind == "navigation":
			if row.get("edit_layout") and not can_manage(page):
				continue
			route = access.card_route(row["target_type"], row["target"])
			if not route:
				continue
			item.update(
				description=_(row.get("description") or ""),
				icon=row.get("icon"),
				data={"route": route, "edit_layout": row.get("edit_layout") and page.name},
				_source_target={"target_type": row["target_type"], "target": row["target"]},
				_identity=stable(configured_rows.get(row["parent"], {}).get("title", row["parent"]), route),
			)
		elif kind == "create":
			dt = row["target"]
			if not access.card_route("DocType", dt) or not frappe.has_permission(dt, "create"):
				continue
			item.update(
				title=_(dt), data={"doctype": dt, "label": _(dt), "icon": frappe.get_meta(dt).get("icon")}
			)
		elif "list_sources" in row:
			# A shared editor can replace all the original DocTypes. Check every linked
			# instance against those current inputs, even if the old ones are unreadable.
			sources = row["list_sources"] if edit else options.get("list_sources", row["list_sources"])
			inputs = [v for v in sources if access.card_route("DocType", v["doctype"])]
			if not inputs or (not edit and not any(v.get("enabled", True) for v in inputs)):
				continue
			item["_inputs"] = inputs
		yield item
