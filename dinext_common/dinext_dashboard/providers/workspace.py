"""Translate authorised Frappe blocks and navigation into independently addressable widgets."""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import strip_html

from dinext_common.permission_checks import quiet_permission_checks

from ..permissions import desk_method
from ..registry import BUILTINS, NATIVE
from .access import HubAccess
from .lists import build_section_personal_lists, merge_doctype_contributions
from .navigation import read


def stable(*parts):
	return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:20]


def native_widgets(page):
	blocks = json.loads(page.content or "[]")
	if not blocks:
		return
	data = desk_method("get_desktop_page", page=frappe.as_json(page))
	access = HubAccess()
	cards = [i for i, block in enumerate(blocks) if block.get("type") == "card"]
	if cards:
		blocks[cards[-1] + 1 : cards[-1] + 1] = [
			{"type": "card", "data": {"card_name": title, "col": 4}}
			for title in ("Custom Documents", "Custom Reports")
		]
	seen = set()
	for index, block in enumerate(blocks):
		kind, config = block.get("type"), block.get("data", {})
		if kind not in NATIVE:
			continue
		name = config.get(f"{kind}_name")
		key = block.get("id") or stable(kind, name or config.get("text"))
		if key in seen:
			key = stable(key, index)
		seen.add(key)
		if kind in ("header", "paragraph", "spacer"):
			value = {"text": frappe.utils.sanitize_html(config.get("text", ""))}
			label = strip_html(value["text"])
		else:
			rows = (data.get(kind + "s") or {}).get("items", [])
			value = next((row for row in rows if row.get("label") in (name, _(name or ""))), None)
			if not value:
				continue
			value = value.as_dict() if hasattr(value, "as_dict") else dict(value)
			if kind == "card":
				value["links"] = [item for item in value["links"] if _permitted_link(access, item)]
				if not value["links"]:
					continue
			if kind == "shortcut" and not _permitted_link(access, value):
				continue
			if kind == "quick_list" and not access.card_route("DocType", value["document_type"]):
				continue
			label = value.get("label")
		yield {
			"id": "native-" + stable(key),
			"kind": kind,
			"title": label or _(NATIVE[kind]),
			"w": frappe.utils.cint(config.get("col")) or 12,
			"data": dict(value),
		}


def _permitted_link(access, item):
	kind = item.get("link_type") or item.get("type")
	if kind in ("Dashboard", "Help"):
		return True
	return access.card_route(kind, item.get("url") or item.get("link_to"))


def catalog_widgets(name, recent_routes):
	payload = read(name, recent_routes or [], identify=True)
	for kind in ("recent", "frequent"):
		if payload.get(f"show_{kind}_pages"):
			yield {
				"id": kind,
				"kind": kind,
				"title": _(BUILTINS[kind]),
				"w": 12,
				"limit": payload["page_list_limit"],
				"data": {"items": payload.get("page_routes", {}).get(kind, [])},
			}
	for section in payload["sections"]:
		label = section["section_key"]
		group = "section-" + stable(name, label)
		yield {
			"id": group,
			"kind": "section",
			"title": section["label"],
			"columns": section["card_columns"],
			"w": 12,
			"data": {"section": label},
		}
		for card in section["items"]:
			yield {
				"id": "card-" + card["key"],
				"kind": "navigation",
				"parent": group,
				"title": card["label"],
				"description": card["description"],
				"icon": card["icon"],
				"app": card.get("app"),
				"data": {"route": card["route"]},
			}
		lists = section.get("lists") or {}
		for action in lists.get("create_actions", []):
			yield {
				"id": "create-" + stable(group, action["doctype"]),
				"kind": "create",
				"parent": group,
				"title": action["label"],
				"data": action,
			}
		for kind in ("attention", "assigned", "liked"):
			if lists.get("show_" + kind):
				yield {
					"id": kind + "-" + group,
					"kind": kind,
					"parent": group,
					"title": _(BUILTINS[kind]),
					"limit": section["list_limit"],
					"data": {"items": lists[kind]},
					"_section": label,
					"_catalog": name,
					"_limit": section["list_limit"],
				}


def expanded_list(row):
	"""The source already passed page and catalog checks. Re-query only for a larger limit."""
	settings = frappe.get_doc("Dinext Workspace Settings", row["_catalog"])
	configs = [
		item
		for (section, _doctype), item in merge_doctype_contributions(settings).items()
		if section == row["_section"]
	]
	lists = build_section_personal_lists(row["_section"], configs, limit=row["limit"])
	return {"items": lists[row["kind"]]} if lists else None


def sources(page, catalog, recent):
	widgets = list(native_widgets(page))
	if catalog:
		# The catalog may have stricter roles than its containing Workspace.
		try:
			with quiet_permission_checks():
				widgets.extend(catalog_widgets(catalog, recent))
		except frappe.PermissionError:
			pass
	return {w["id"]: {**w, "source": page.name, "ref": w["id"]} for w in widgets}
