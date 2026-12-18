"""Carry the Single's publication rules onto the already placed instances."""

import json
from collections import defaultdict

import frappe
from frappe.utils import cint

from dinext_common.dinext_dashboard import layouts, shared_settings
from dinext_common.dinext_dashboard.composition import overlay
from dinext_common.dinext_dashboard.registry import registry
from dinext_common.portal.employee_events import DEFAULT_DAYS, KINDS, published_policy, valid_period

LEGACY = "Portal Employee Event Settings"


def legacy_settings(values, assignments):
	roles = defaultdict(list)
	for assignment in assignments:
		roles[assignment.parentfield].append(assignment.role)
	configs = {}
	for kind, (prefix, _) in KINDS.items():
		audience = list(dict.fromkeys(roles[f"{prefix}_roles"]))
		if not audience and not any(key.startswith(f"{prefix}_") for key in values):
			continue
		days = cint(values.get(f"{prefix}_days"))
		disabled = not (cint(values.get(f"{prefix}_enabled")) and audience and valid_period(days))
		options = {"days": days if valid_period(days) else DEFAULT_DAYS}
		if kind == "portal_birthdays":
			options["policy"] = values.get("birthday_policy")
			disabled = disabled or not published_policy(options["policy"])
		configs[kind] = {
			"kind": kind,
			"roles": audience,
			"disabled": disabled,
			"options": json.dumps(options, ensure_ascii=False),
		}
	return configs


def expand(row, presets):
	preset = presets.get(row.get("preset"))
	return {**preset, **row} if preset else row


def migrate_rows(rows, base, configs, presets, *, personal=False):
	result = dict(rows)
	for key, definition in overlay(base, rows).items():
		if definition.get("removed"):
			continue
		row = expand(definition, presets)
		kind = row.get("kind")
		if kind not in configs or shared_settings.KEY in definition:
			continue
		if personal:
			if key not in rows:
				continue
			original = base.get(key, {})
			changes = rows[key]
			inherited = expand(original, presets)
			preset_changed = changes.get("preset") and changes["preset"] != original.get("preset")
			if kind == inherited.get("kind") and not preset_changed and not {"roles", "disabled"}.intersection(changes):
				continue
		settings = dict(configs[kind])
		if row.get("roles"):
			settings["legacy_roles"] = row["roles"]
		settings["disabled"] = settings["disabled"] or bool(row.get("disabled"))
		result[key] = {**shared_settings.appearance(rows.get(key, {})), shared_settings.KEY: settings}
	return result


def execute():
	# Frappe removes orphan DocTypes after post_model_sync patches. Read the raw
	# settings here because the old controller is no longer shipped.
	if not frappe.db.exists("DocType", LEGACY):
		return
	configs = legacy_settings(
		frappe.db.get_singles_dict(LEGACY),
		frappe.get_all(
			"Has Role", filters={"parent": LEGACY, "parenttype": LEGACY},
			fields=["parentfield", "role"], order_by="idx asc",
		),
	)
	if not configs:
		return
	apps = registry()
	presets = {key: value["definition"] for key, value in apps.presets.items()}
	presets.update({
		row.name: json.loads(row.definition)
		for row in frappe.get_all(layouts.PRESET, fields=["name", "definition"])
	})
	by_workspace = defaultdict(dict)
	for doc in frappe.get_all(layouts.LAYOUT, fields=["workspace", "scope_user", "definition", "enabled"]):
		by_workspace[doc.workspace][doc.scope_user] = doc
	for name, page in apps.pages.items():
		if any(widget.get("kind") in configs for widget in page.get("widgets", [])):
			by_workspace.setdefault(name, {})
	for workspace, docs in by_workspace.items():
		if not frappe.db.exists("Workspace", workspace):
			continue
		defaults = apps.apply(workspace, apps.pages.get(workspace, {}).get("widgets", []))
		migrate_workspace(workspace, docs, defaults, configs, presets)


def migrate_workspace(workspace, docs, defaults, configs, presets):
	shared = docs.get(layouts.PUBLIC)
	original = layouts.changes(shared)
	updated = migrate_rows(original, defaults, configs, presets)
	if updated != original:
		layouts.write(workspace, layouts.PUBLIC, updated, enabled=shared.enabled if shared else True)
	# Detect the old effective kind on personal rows before moving its audience.
	base = overlay(defaults, original)
	for scope, doc in docs.items():
		if scope == layouts.PUBLIC:
			continue
		original = layouts.changes(doc)
		updated = migrate_rows(original, base, configs, presets, personal=True)
		if updated != original:
			layouts.write(workspace, scope, updated, enabled=doc.enabled)
