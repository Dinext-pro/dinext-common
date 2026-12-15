"""Dashboard providers are installed application code. No executable names come from layouts."""

from __future__ import annotations

from dataclasses import dataclass, field

import frappe
from frappe import _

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
	"""Only this provider knows the three bundled page/catalog bindings."""
	return {"pages": {name: {"catalog": name} for name in ("Dinext", "Settings", "Information Security")}}


@dataclass
class Registry:
	types: dict = field(default_factory=dict)
	presets: dict = field(default_factory=dict)
	pages: dict = field(default_factory=dict)
	patches: list = field(default_factory=list)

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
	if frappe.db.exists("DocType", "Dinext Dashboard Layout"):
		names.update(
			frappe.get_all(
				"Dinext Dashboard Layout", filters={"scope_user": "*", "enabled": 1}, pluck="workspace"
			)
		)
	return names
