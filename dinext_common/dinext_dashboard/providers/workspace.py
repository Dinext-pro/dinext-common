"""Translate authorised Frappe blocks and navigation into independently addressable widgets."""

from __future__ import annotations

import json
from html import unescape

import frappe
from frappe import _
from frappe.utils import strip_html

from ..permissions import desk_method
from ..registry import NATIVE
from .navigation import navigation_widgets, stable
from .snapshot import workspace_content

# Defaults from the Desk Workspace block constructors for blocks without a col.
WIDTH = {"number_card": 4, "shortcut": 3, "quick_list": 4, "card": 4}
CUSTOM_CARDS = ("Custom Documents", "Custom Reports")


def identified_blocks(blocks):
	blocks = list(blocks)
	cards = [i for i, block in enumerate(blocks) if block.get("type") == "card"]
	if cards:
		blocks[cards[-1] + 1 : cards[-1] + 1] = [
			{"type": "card", "data": {"card_name": title, "col": 4}} for title in CUSTOM_CARDS
		]
	seen = set()
	for index, block in enumerate(blocks):
		kind, config = block.get("type"), block.get("data", {})
		name = config.get(f"{kind}_name")
		key = block.get("id") or stable(kind, name or config.get("text"))
		while key in seen:
			key = stable(key, index)
		seen.add(key)
		yield "native-" + stable(key), block


def native_widgets(page, access, snapshot=None, *, metadata=False):
	blocks = snapshot["blocks"] if snapshot is not None else json.loads(page.content or "[]")
	if not blocks:
		return
	with workspace_content(page, snapshot, metadata=metadata):
		data = desk_method("get_desktop_page", page=frappe.as_json(page))
	for key, block in identified_blocks(blocks):
		kind, config = block.get("type"), block.get("data", {})
		name = config.get(f"{kind}_name")
		if snapshot is not None and "widget" in block:
			yield {**block["widget"], "id": key}
			continue
		if kind not in NATIVE:
			continue
		if kind in ("header", "paragraph", "spacer"):
			value = {"text": frappe.utils.sanitize_html(config.get("text", ""))}
			label = strip_html(value["text"])
		else:
			rows = (data.get(kind + "s") or {}).get("items", [])
			labels = {unescape(name or ""), unescape(_(name or ""))}
			value = next((row for row in rows if unescape(row.get("label") or "") in labels), None)
			if not value:
				continue
			value = value.as_dict() if callable(getattr(value, "as_dict", None)) else dict(value)
			if kind == "card":
				if metadata:
					if not any(_permitted_link(access, item, metadata=True) for item in value["links"]):
						continue
				else:
					value["links"] = [item for item in value["links"] if _permitted_link(access, item)]
				if not value["links"]:
					continue
			if kind == "shortcut" and not _permitted_link(access, value, metadata=metadata):
				continue
			if kind == "quick_list" and not access.card_route("DocType", value["document_type"]):
				continue
			label = value.get("label")
		yield {
			"id": key,
			"kind": kind,
			"title": label or _(NATIVE[kind]),
			"w": min(12, max(1, frappe.utils.cint(config.get("col")) or WIDTH.get(kind, 12))),
			"data": dict(value),
			**({"_record_name": name} if kind == "onboarding" else {}),
		}


def _permitted_link(access, item, *, metadata=False):
	kind = item.get("link_type") or item.get("type")
	if kind in ("Dashboard", "Help"):
		return True
	kind = {"doctype": "DocType", "report": "Report", "page": "Page", "url": "URL"}.get(kind, kind)
	check = access.discover if metadata else access.card_route
	return check(kind, item.get("url") or item.get("link_to"))


def sources(page, registry, access, snapshot=None, *, layout=None, edit=False, metadata=False):
	widgets = list(native_widgets(page, access, snapshot, metadata=metadata))
	widgets.extend(navigation_widgets(page, registry, access, layout, edit=edit))
	return {w["id"]: {**w, "source": page.name, "ref": w["id"]} for w in widgets}
