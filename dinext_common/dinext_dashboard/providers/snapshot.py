"""Freeze Workspace configuration, never a viewer's filtered response or live records."""

from contextlib import contextmanager
from copy import copy

import frappe
from frappe import _
from frappe.desk.desktop import get_custom_reports_and_doctypes
from frappe.utils import escape_html

from .. import layouts, restrictions
from ..registry import NATIVE, enabled_pages

TABLES = ("charts", "shortcuts", "links", "quick_lists", "number_cards", "custom_blocks")


def workspace_onload(doc, method=None):
	"""Keep native settings editable while the dashboard owns the widget tables."""
	if doc.name in enabled_pages():
		doc.set_onload("dinext_dashboard_widget_fields", TABLES)
		if restrictions.can_configure(doc):
			base = layouts.get_layout(doc.name, layouts.PUBLIC)
			doc.set_onload("dinext_dashboard_restrictions", restrictions.settings(base))


def capture(name, registry):
	doc = frappe.get_doc("Workspace", name)
	blocks = frappe.parse_json(doc.content or "[]")
	if not isinstance(blocks, list):
		frappe.throw(_("Invalid Workspace content"))
	adapters = registry.adapters()
	issues = []
	result = []
	for index, block in enumerate(blocks, 1):
		kind = block.get("type") if isinstance(block, dict) else None
		if not isinstance(kind, str) or not isinstance(block.get("data", {}), dict):
			issues.append(f"#{index} ?")
		elif kind in NATIVE:
			result.append({key: block[key] for key in ("type", "data", "id") if key in block})
		elif kind in adapters:
			target, convert = adapters[kind]
			config = frappe.get_attr(convert)(workspace=name, block=block)
			layouts.validate(config)
			result.append({"id": block.get("id"), "type": kind, "widget": {**config, "kind": target}})
		else:
			issues.append(f"#{index} {escape_html(kind)}")
	if issues:
		frappe.throw(_("Dashboard cannot import Workspace blocks {0}.").format(", ".join(issues)))
	# Store only child configuration. Roles, routing and ownership stay on Workspace.
	tables = {field: [row.as_dict(no_default_fields=True) for row in doc.get(field)] for field in TABLES}
	if not doc.hide_custom and any(b["type"] == "card" for b in result):
		for card in get_custom_reports_and_doctypes(doc.module):
			if card.links:
				tables["links"].append({"type": "Card Break", "label": card.label})
				tables["links"].extend(card.links)
	return {"blocks": result, "tables": tables}


@contextmanager
def workspace_content(page, snapshot, *, metadata=False):
	"""Let installed get_desktop_page overrides filter a request-local Workspace copy.

	Desk loads the document by name even when given page content. Shadow just that
	local cache entry for the call. No writes to Redis or the original document.
	"""
	if not snapshot and not metadata:
		yield
		return
	original = frappe.get_cached_doc("Workspace", page.name)
	doc = copy(original)
	if snapshot is not None:
		doc.content = frappe.as_json(snapshot["blocks"])
		for field, rows in snapshot["tables"].items():
			doc.set(field, [dict(row) for row in rows])
		doc.hide_custom = 1
	if metadata:
		doc.content = "[]"
		doc.hide_custom = 1
		for field in ("charts", "number_cards", "custom_blocks"):
			doc.set(field, [])
	key = frappe.cache.make_key(frappe.get_document_cache_key("Workspace", page.name))
	cache = frappe.local.cache
	cache[key] = doc
	try:
		yield
	finally:
		cache[key] = original
