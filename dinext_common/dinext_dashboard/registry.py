"""Dashboard providers are installed application code. No executable names come from layouts."""

from __future__ import annotations

from dataclasses import dataclass, field

import frappe
from frappe import _

from . import layouts

NATIVE = {
	"number_card": "Number Card",
	"chart": "Dashboard Chart",
	"shortcut": "Shortcut",
	"card": "Link Card",
	"quick_list": "Quick List",
	"custom_block": "Custom HTML Block",
	"onboarding": "Onboarding",
	"header": "Heading",
	"paragraph": "Paragraph",
	"spacer": "Spacer",
}
BUILTINS = {
	**NATIVE,
	"section": "Section",
	"navigation": "Navigation Card",
	"create": "Quick Create",
	"recent": "Recent Pages",
	"frequent": "Frequent Pages",
	"assigned": "Assigned to Me",
	"attention": "Needs Attention",
	"liked": "Liked",
}


def standard_pages():
	from dinext_common.infosec import workspace as security
	from dinext_common.setup.workspace import (
		DINEXT_DOCUMENTATION_CARD,
		DINEXT_WORKSPACE,
		MY_APPROVALS_CARD,
		SETTINGS_WORKSPACE,
	)

	from .providers.navigation import settings_cards

	return {
		"priority": 70,
		"pages": {
			DINEXT_WORKSPACE: {"landmarks": {DINEXT_DOCUMENTATION_CARD["target"]: "help"}},
			SETTINGS_WORKSPACE: {},
			security.WORKSPACE: {},
		},
		"sources": {
			DINEXT_WORKSPACE: {
				"recent": True,
				"frequent": True,
				"items": [DINEXT_DOCUMENTATION_CARD, MY_APPROVALS_CARD],
			},
			SETTINGS_WORKSPACE: {
				"items": settings_cards(),
				"sections": [
					{"section": "Workspaces", "list_limit": 3, "card_columns": 3},
					{"section": "Configuration", "card_columns": 5},
				],
			},
			security.WORKSPACE: security.dashboard_sources(),
		},
	}


@dataclass
class Registry:
	types: dict = field(default_factory=dict)
	presets: dict = field(default_factory=dict)
	pages: dict = field(default_factory=dict)
	patches: list = field(default_factory=list)
	sources: dict = field(default_factory=dict)

	def adapters(self):
		adapters = {}
		for kind, spec in self.types.items():
			if block := spec.get("workspace_block"):
				if block in NATIVE or block in adapters:
					frappe.throw(_("Duplicate dashboard definition {0}").format(block))
				adapters[block] = (kind, spec["convert"])
		return adapters

	def apply(self, name, widgets):
		by_id = {item["id"]: item for item in widgets}
		for op in self.patches:
			if op["page"] != name:
				continue
			key = op["id"]
			action = op["action"]
			if action == "remove":
				by_id.pop(key, None)
			elif action == "add":
				by_id.setdefault(key, {**op["values"], "id": key})
			elif action in ("update", "move") and key in by_id:
				by_id[key] = {**by_id[key], **op["values"], "id": key}
		return by_id


def registry():
	result = Registry()
	providers = [(path, frappe.get_attr(path)()) for path in frappe.get_hooks("dinext_dashboard_providers")]
	for _path, provider in sorted(providers, key=lambda row: (row[1].get("priority", 0), row[0])):
		for attr in ("types", "presets", "pages"):
			for key, value in provider.get(attr, {}).items():
				target = getattr(result, attr)
				if key in target or (attr == "types" and key in BUILTINS):
					frappe.throw(_("Duplicate dashboard definition {0}").format(key))
				target[key] = value
		for page, spec in provider.get("sources", {}).items():
			result.sources.setdefault(page, []).append((_path.split(".")[0], spec))
		result.patches.extend(provider.get("patches", []))
	return result


def provision():
	"""Install declared pages once. Existing site settings always belong to Workspace."""
	for name, page in registry().pages.items():
		if "workspace" not in page or frappe.db.exists("Workspace", name):
			continue
		frappe.get_doc(
			{
				"doctype": "Workspace",
				"module": "Dinext Dashboard",
				"content": "[]",
				"public": 1,
				**page["workspace"],
				"label": name,
				"title": name,
			}
		).insert(ignore_permissions=True)


def enabled_pages():
	names = set(registry().pages)
	if frappe.db.exists("DocType", layouts.LAYOUT):
		names.update(
			frappe.get_all(
				layouts.LAYOUT, filters={"scope_user": layouts.PUBLIC, "enabled": 1}, pluck="workspace"
			)
		)
	return names
