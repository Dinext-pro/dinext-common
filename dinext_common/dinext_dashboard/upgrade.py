"""One-way transition from the named and Single catalogs, before Frappe's orphan cleanup."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import frappe
from frappe import _

from . import layouts
from .providers.navigation import card_id, definitions
from .registry import registry

LEGACY = "Dinext Workspace Settings"
CHILDREN = {"items": "Item", "sections": "Section", "lists": "DocType"}
CALLS = re.compile(
	r"\b(?:get_(?:workspace|dinext|settings)_hub|register_hub_(?:items|sections|doctype_items)|"
	r"dinext_hub_target_access|dinext_common\.(?:workspace_hub|setup\.hub_catalog))\b"
	r"|Dinext Workspace Settings|dinext-workspace-settings",
	re.I,
)


def dependencies():
	"""Report locations, never script contents, while installed extensions can still be updated."""
	from dinext_common.infosec.workspace import REPORT_STREAMS

	for app in frappe.get_installed_apps():
		if app == "dinext_common":
			continue
		root = Path(frappe.get_app_path(app))
		for folder, dirs, names in os.walk(root):
			dirs[:] = [
				d
				for d in dirs
				if d not in {"node_modules", "dist", "vendor", "tests", "patches", "__pycache__"}
			]
			for path in (Path(folder) / file for file in names if file.endswith((".js", ".py", ".ts"))):
				if path.name.startswith("test_") or path.stat().st_size > 2_000_000:
					continue
				if CALLS.search(path.read_text(errors="replace")):
					yield str(path.relative_to(root.parent))
	for dt, field in (
		("Client Script", "script"),
		("Server Script", "script"),
		("Custom HTML Block", "script"),
		("Custom HTML Block", "html"),
		("Workspace", "content"),
		("Web Page", "javascript"),
	):
		if frappe.db.has_column(dt, field):
			for row in frappe.db.get_values(dt, {}, ["name", field], as_dict=True):
				if dt == "Custom HTML Block" and row.name in {
					"Dinext Hub",
					"Dinext Settings Hub",
					"Information Security Hub",
				}:
					from .migration import LEGACY_BLOCKS, _stock

					if any(
						row.name == block and _stock(frappe.get_doc(dt, block), page)
						for page, block in LEGACY_BLOCKS.items()
					):
						continue
				if CALLS.search(row[field] or ""):
					yield f"{dt} / {row.name}"
	for report in frappe.get_all("Report", {"ref_doctype": LEGACY}, pluck="name"):
		if report not in REPORT_STREAMS:
			yield f"Report / {report}"
	for dt, parent in (("Custom Field", "dt"), ("DocField", "parent")):
		for field in frappe.get_all(dt, {"options": ["like", LEGACY + "%"]}, [parent, "fieldname"]):
			if field[parent] != LEGACY:
				yield f"{field[parent]} / {field.fieldname}"
	for dt, field in (("Custom Field", "dt"), ("Property Setter", "doc_type"), ("Custom DocPerm", "parent")):
		for name in frappe.get_all(dt, {field: ["like", LEGACY + "%"]}, pluck="name"):
			yield f"{dt} / {name}"


def preflight():
	if not frappe.db.exists("DocType", LEGACY):
		return
	issues = sorted(set(dependencies()))
	if issues:
		frappe.throw(_("Update these Workspace integrations before migration") + " — " + ", ".join(issues))


def legacy_pages():
	"""Read raw values. The deleted DocType controllers must never be imported on upgrades."""
	single = frappe.db.get_value("DocType", LEGACY, "issingle")
	if single:
		pages = {LEGACY: {"name": LEGACY, **frappe.db.get_singles_dict(LEGACY)}}
	else:
		pages = {r.name: r for r in frappe.db.get_values(LEGACY, {}, "*", as_dict=True)}
	for key, suffix in CHILDREN.items():
		dt = f"{LEGACY} {suffix}"
		if not frappe.db.table_exists(dt):
			continue
		for row in frappe.db.get_values(dt, {}, "*", as_dict=True, order_by="idx asc"):
			if row.parent == LEGACY and not single:
				row.parent = "Dinext"
				pages.setdefault(row.parent, {"name": row.parent})
			if row.parent not in pages:
				frappe.throw(_("Unmatched dashboard source {0}").format(row.name))
			pages[row.parent].setdefault(key, []).append(row)
	for parent, page in pages.items():
		name = "Dinext" if parent == LEGACY else parent
		if not frappe.db.exists("Workspace", name):
			frappe.throw(_("Missing Workspace for dashboard {0}").format(name))
		page["roles"] = frappe.get_all("Has Role", {"parenttype": LEGACY, "parent": parent}, pluck="role")
		yield name, page


def convert(name, page, providers, workspace_roles):
	"""Keep explicit differences and source order. Preserve custom sources as full definitions."""
	from dinext_common.infosec.workspace import LAYOUT_URL, WORKSPACE

	defaults = definitions(name, providers.sources.get(name, ()))
	aliases = {}
	for card in page.get("items", []):
		if name == WORKSPACE and card["target"] == "/app/dinext-workspace-settings/Information%20Security":
			card.update(target=LAYOUT_URL, edit_layout=True)
		key = card_id(name, card)
		aliases["card-" + card["name"]] = key
	rows = definitions(name, [("", page)])
	delta = {}
	for kind in ("frequent", "recent"):
		if int(page.get(f"show_{kind}_pages", kind in defaults)):
			rows.update(definitions(name, [("", {kind: True})]))
		elif kind in defaults:
			delta[kind] = {"disabled": True}
	for key, row in rows.items():
		old = defaults.get(key, {})
		diff = {k: v for k, v in row.items() if old.get(k) != v}
		if diff:
			delta[key] = diff
	result = {"widgets": delta, "order": [k for k in ("recent", "frequent") if k in rows]}
	result["order"].extend(k for k in rows if k not in result["order"])
	roles = set(page.get("roles", []))
	if roles and roles != set(workspace_roles):
		result["roles"] = sorted(roles)
	return result, aliases


def remap(rows, page, aliases):
	result = {}
	for key, row in rows.items():
		new = aliases.get(page, {}).get(key, key)
		if new in result:
			frappe.throw(_("Duplicate dashboard definition {0}").format(new))
		item = dict(row)
		if item.get("ref"):
			item["ref"] = aliases.get(item.get("source"), {}).get(item["ref"], item["ref"])
		result[new] = item
	return result


def execute():
	"""Post-model-sync patch. Failure prevents Frappe reaching remove_orphan_doctypes."""
	if not frappe.db.exists("DocType", LEGACY):
		return
	from dinext_common.infosec.workspace import REPORT_STREAMS

	for report in REPORT_STREAMS:
		if frappe.db.get_value("Report", report, "ref_doctype") == LEGACY:
			frappe.db.set_value("Report", report, "ref_doctype", "Workspace")
			frappe.clear_document_cache("Report", report)
	apps = registry()
	aliases, migrated = {}, {}
	for name, page in legacy_pages():
		roles = frappe.get_all("Has Role", {"parenttype": "Workspace", "parent": name}, pluck="role")
		migrated[name], aliases[name] = convert(name, page, apps, roles)
		print(f"Dashboard migration: {name} ({len(aliases[name])} cards)")
	for doc in frappe.get_all(layouts.LAYOUT, fields=["workspace", "scope_user", "definition", "enabled"]):
		changes = layouts.changes(doc)
		rows = remap(changes, doc.workspace, aliases)
		data = migrated.pop(doc.workspace, None) if doc.scope_user == layouts.PUBLIC else None
		if rows != changes or data is not None:
			layouts.write(doc.workspace, doc.scope_user, rows, enabled=doc.enabled, migrated=data)
	for name, data in migrated.items():
		layouts.write(name, layouts.PUBLIC, {}, enabled=name in apps.pages, migrated=data)
	for preset in frappe.get_all(layouts.PRESET, fields=["name", "definition"]):
		old = json.loads(preset.definition)
		new = remap({"preset": old}, None, aliases)["preset"]
		if new != old:
			frappe.db.set_value(
				layouts.PRESET, preset.name, "definition", json.dumps(new, ensure_ascii=False)
			)
	for name, cards in aliases.items():
		from .providers.navigation import configured

		rows = configured(name, apps, layouts.get_layout(name, layouts.PUBLIC))
		if set(cards.values()) - rows.keys():
			frappe.throw(_("Dashboard migration incomplete for {0}").format(name))
	frappe.db.delete("Has Role", {"parenttype": LEGACY})
