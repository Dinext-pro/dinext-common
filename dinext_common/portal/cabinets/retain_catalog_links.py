"""Complete sparse cabinet overrides before retiring the default shortcut."""

import json

import frappe

from dinext_common.dinext_dashboard import layouts
from dinext_common.portal.cabinets.registry import CABINET

KEY = "cabinet-catalog"


def retained(delta):
	# A linked source or preset supplies its own definition. Never make a
	# hidden, removed or unconfigured stock shortcut visible again.
	if not delta or any(delta.get(key) for key in ("removed", "disabled", "preset", "source", "ref")):
		return None
	if delta.get("kind", "portal_action") != "portal_action":
		return None
	return {
		"kind": "portal_action",
		"x": 8,
		"y": 2,
		"w": 4,
		"h": 2,
		"options": json.dumps({"action": "catalog"}),
		**delta,
	}


def execute():
	# The private layout store holds only changed fields. Complete the shared
	# layer first so personal changes keep inheriting future edits to it.
	shared = layouts.get_layout(CABINET, layouts.PUBLIC)
	shared_delta = layouts.changes(shared).get(KEY)
	for row in frappe.get_all(
		layouts.LAYOUT, filters={"workspace": CABINET}, fields=["name", "scope_user", "definition"]
	):
		if row.scope_user != layouts.PUBLIC and shared_delta:
			continue
		definition = json.loads(row.definition)
		widgets = definition.get("widgets") or {}
		original = widgets.get(KEY)
		updated = retained(original)
		if updated and updated != original:
			widgets[KEY] = updated
			frappe.db.set_value(layouts.LAYOUT, row.name, "definition", json.dumps(definition, ensure_ascii=False))
