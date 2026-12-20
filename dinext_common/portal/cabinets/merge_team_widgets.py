"""Move saved Team Today widgets to the combined team overview."""

import json

import frappe

from dinext_common.dinext_dashboard import layouts
from dinext_common.portal.cabinets.registry import TEAM

FORMER_ID = "team-today"
OVERVIEW_ID = "team-directory"
FORMER_KIND = "portal_team_today"
OVERVIEW_KIND = "portal_team_directory"


def upgrade_widget(row):
	if row.get("kind") == FORMER_KIND:
		return {**row, "kind": OVERVIEW_KIND}
	return row


def options(row):
	try:
		values = json.loads(row.get("options") or "{}")
	except (TypeError, ValueError):
		return {}
	return values if isinstance(values, dict) else {}


def upgrade_widgets(workspace, widgets):
	updated = {key: upgrade_widget(row) for key, row in widgets.items()}
	former = widgets.get(FORMER_ID)
	if (
		workspace != TEAM
		or former is None
		or former.get("kind", FORMER_KIND) != FORMER_KIND
		or any(former.get(field) for field in ("source", "ref", "preset"))
	):
		return updated

	updated.pop(FORMER_ID)
	overview = updated.get(OVERVIEW_ID, {})
	days = options(former).get("days")
	if days is not None and not any(overview.get(field) for field in ("source", "ref", "preset")):
		values = options(overview)
		if "days" not in values:
			updated[OVERVIEW_ID] = {**overview, "options": json.dumps({**values, "days": days})}
	return updated


def execute():
	kind_filter = ["like", f'%"{FORMER_KIND}"%']
	for name in frappe.get_all(
		layouts.LAYOUT, or_filters={"workspace": TEAM, "definition": kind_filter}, pluck="name"
	):
		row = frappe.db.get_value(layouts.LAYOUT, name, ["workspace", "definition"], as_dict=True, for_update=True)
		if not row:
			continue
		definition = json.loads(row.definition)
		widgets = definition.get("widgets") or {}
		updated = upgrade_widgets(row.workspace, widgets)
		if updated != widgets:
			definition["widgets"] = updated
			frappe.db.set_value(layouts.LAYOUT, name, "definition", json.dumps(definition, ensure_ascii=False))

	for name in frappe.get_all(layouts.PRESET, filters={"definition": kind_filter}, pluck="name"):
		raw = frappe.db.get_value(layouts.PRESET, name, "definition", for_update=True)
		if not raw:
			continue
		definition = json.loads(raw)
		updated = upgrade_widget(definition)
		if updated != definition:
			frappe.db.set_value(layouts.PRESET, name, "definition", json.dumps(updated, ensure_ascii=False))
