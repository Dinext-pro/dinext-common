"""Small, property-level changes. Runtime payloads are never accepted as layout input."""

import json
import re

import frappe
from frappe import _
from frappe.utils.response import json_handler

from .permissions import require

LAYOUT = "Dinext Dashboard Layout"
PRESET = "Dinext Widget Preset"
PUBLIC = "*"
TEXT = {
	"title",
	"description",
	"icon",
	"target",
	"target_type",
	"parent",
	"kind",
	"ref",
	"source",
	"preset",
	"filters",
	"links",
	"text",
	"view",
	"options",
}
NUMBERS = {"w": (1, 12), "h": (1, 250), "x": (0, 11), "y": (0, 10000), "limit": (1, 100), "columns": (1, 12)}
COLORS = ("", "blue", "green", "red", "yellow", "orange", "purple", "gray", "pink", "cyan")
CHOICES = {
	"accent": COLORS,
	"background": COLORS,
	"align": ("", "left", "center", "right"),
	"density": ("", "compact", "normal", "spacious"),
	"spacing": ("compact", "normal", "spacious"),
	"border": ("", "none", "line", "accent"),
}
PLACING = {"w", "h", "x", "y", "parent", "removed", "auto_height"}
KEY = re.compile(r"[A-Za-z0-9_.:-]{1,140}")
RESERVED = {"__proto__", "constructor", "prototype"}


SHARED_FIELDS = {"roles", "disabled"}
SOURCE_FIELDS = SHARED_FIELDS | {"list_sources"}


def validate_sources(rows):
	require(isinstance(rows, list) and 0 < len(rows) <= 40)
	for row in rows:
		require(isinstance(row, dict) and row.keys() <= {"doctype", "filters", "enabled"})
		require(isinstance(row.get("doctype"), str) and 0 < len(row["doctype"]) <= 140)
		require(isinstance(row.get("filters", []), list) and type(row.get("enabled", True)) is bool)


def validate(values):
	require(isinstance(values, dict) and len(json.dumps(values)) <= 32000)
	for key, value in values.items():
		require(key in TEXT or key in NUMBERS or key in CHOICES or key in SOURCE_FIELDS or key in PLACING)
		if value is None:
			continue
		if key == "roles":
			require(isinstance(value, list) and len(value) <= 200)
			require(all(isinstance(role, str) and 0 < len(role) <= 140 for role in value))
		elif key == "list_sources":
			validate_sources(value)
		elif key in TEXT:
			require(
				isinstance(value, str)
				and len(value) <= (8000 if key in ("filters", "links", "text", "options") else 1024)
			)
			if key == "icon":
				require(re.fullmatch(r"[\w -]{0,100}", value))
			if key not in {"options", "filters", "links"}:
				require("<" not in value and ">" not in value)
		elif key in NUMBERS:
			lo, hi = NUMBERS[key]
			require(type(value) is int and lo <= value <= hi)
		elif key in CHOICES:
			require(value in CHOICES[key])
			if key == "spacing" and "kind" in values:
				require(values["kind"] == "section")
		else:
			require(type(value) is bool)


def merge(entries, patch):
	"""Apply only touched keys. A null entry resets the widget in this layer."""
	result = dict(entries)
	for key, delta in patch.items():
		require(isinstance(key, str) and KEY.fullmatch(key) and key not in RESERVED)
		if delta is None:
			result.pop(key, None)
			continue
		require(isinstance(delta, dict))
		# The editor can reset an instance and then make new changes before saving.
		values = delta.copy()
		reset = values.pop("reset", False)
		require(type(reset) is bool)
		validate(values)
		row = {**({} if reset else result.get(key, {})), **values}
		result[key] = {k: v for k, v in row.items() if v is not None}
		if not result[key]:
			del result[key]
	return result


def get_layout(workspace, scope):
	name = frappe.db.get_value(LAYOUT, {"workspace": workspace, "scope_user": scope})
	return frappe.get_doc(LAYOUT, name) if name else None


def changes(doc):
	return (json.loads(doc.definition).get("widgets") or {}) if doc else {}


def snapshot(doc):
	return json.loads(doc.definition).get("snapshot") if doc and doc.definition else None


def navigation(doc):
	return json.loads(doc.definition).get("navigation", {}) if doc and doc.definition else {}


def write(workspace, scope, rows, *, enabled=True, baseline=None, restrictions=None, migrated=None):
	doc = get_layout(workspace, scope) or frappe.new_doc(LAYOUT)
	doc.workspace, doc.scope_user, doc.enabled = workspace, scope, int(enabled)
	definition = {"version": 2, "widgets": rows}
	if scope == PUBLIC:
		if migrated is None:
			migrated = navigation(doc)
		if migrated:
			definition["navigation"] = migrated
		if restrictions is not None:
			doc.update(restrictions)
		if baseline is None:
			baseline = snapshot(doc)
		if baseline is not None:
			definition["snapshot"] = baseline
	doc.definition = json.dumps(definition, default=json_handler, ensure_ascii=False)
	doc.save(ignore_permissions=True)
	return doc


def check_revision(expected, actual):
	if expected != actual:
		frappe.throw(_("This dashboard changed. Reload it before saving."), frappe.TimestampMismatchError)


def cleanup_workspace(doc, method=None):
	"""Removing a Workspace must not be blocked by its private layout links."""
	if frappe.db.exists("DocType", LAYOUT):
		frappe.db.delete(LAYOUT, {"workspace": doc.name})


def rename_workspace(doc, method, old, new, merge=False):
	"""Frappe updates the Workspace Link. Also update references inside saved definitions."""
	for doctype in (LAYOUT, PRESET):
		if not frappe.db.exists("DocType", doctype):
			continue
		for record in frappe.db.get_values(
			doctype,
			filters={"definition": ["like", f"%{json.dumps(old, ensure_ascii=False)}%"]},
			fieldname=["name", "definition"],
			as_dict=True,
			for_update=True,
		):
			definition = json.loads(record.definition)
			rows = [definition]
			if doctype == LAYOUT:
				rows = [
					*definition["widgets"].values(),
					*definition.get("navigation", {}).get("widgets", {}).values(),
				]
			changed = False
			for row in rows:
				if row.get("source") == old:
					row["source"] = new
					changed = True
				if row.get("target_type") == "Workspace" and row.get("target") == old:
					row["target"] = new
					changed = True
			if changed:
				frappe.db.set_value(
					doctype, record.name, "definition", json.dumps(definition, ensure_ascii=False)
				)


def rename_user(doc, method, old, new, merge=False):
	for doctype in (LAYOUT, PRESET):
		if frappe.db.exists("DocType", doctype):
			frappe.db.set_value(doctype, {"scope_user": old}, "scope_user", new)


def cleanup_user(doc, method=None):
	"""A new account reusing an email must not inherit the previous user's settings."""
	for doctype in (LAYOUT, PRESET):
		if frappe.db.exists("DocType", doctype):
			frappe.db.delete(doctype, {"scope_user": doc.name})
