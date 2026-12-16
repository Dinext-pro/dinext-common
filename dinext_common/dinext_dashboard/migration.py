"""Retire only stock navigation blocks. Keep the registration tables used by other apps."""

import json

import frappe

from . import layouts
from .providers.snapshot import capture
from .registry import provision, registry

LEGACY_BLOCKS = {
	"Dinext": "Dinext Hub",
	"Settings": "Dinext Settings Hub",
	"Information Security": "Information Security Hub",
}


def _stock(block, page):
	script = "".join((block.script or "").split())
	return (
		block.html == f'<div class="dinext-workspace-hub" data-settings-name="{page}"></div>'
		and not block.style
		and not block.private
		and script
		in {
			'frappe.require(["/assets/dinext_common/js/workspace_hub.js"],()=>{dinext_common.workspace_hub.mount(root_element);});',
			'frappe.require("/assets/dinext_common/js/workspace_hub.js",()=>dinext_common.workspace_hub.mount(root_element,"InformationSecurity"));',
		}
	)


def detach():
	"""Run before sync as well, so a site with an older Workspace keeps its other blocks."""
	for name, block_name in LEGACY_BLOCKS.items():
		if not frappe.db.exists("Workspace", name) or not frappe.db.exists("Custom HTML Block", block_name):
			continue
		if not _stock(frappe.get_doc("Custom HTML Block", block_name), name):
			continue
		page = frappe.get_doc("Workspace", name)
		blocks = json.loads(page.content or "[]")
		remaining = [
			b
			for b in blocks
			if not (
				b.get("type") == "custom_block" and b.get("data", {}).get("custom_block_name") == block_name
			)
		]
		matches = [
			r for r in page.custom_blocks if r.custom_block_name == block_name and r.label == block_name
		]
		if matches or remaining != blocks:
			for child in matches:
				frappe.db.delete(child.doctype, {"name": child.name})
			frappe.db.set_value("Workspace", name, "content", json.dumps(remaining, ensure_ascii=False))
			frappe.clear_document_cache("Workspace", name)


def upgrade_layouts():
	apps = registry()
	for doc in frappe.get_all(
		layouts.LAYOUT,
		filters={"enabled": 1, "scope_user": layouts.PUBLIC},
		fields=["workspace", "definition"],
	):
		if doc.workspace in apps.pages or layouts.snapshot(doc) is not None:
			continue
		try:
			baseline = capture(doc.workspace, apps)
		except frappe.ValidationError as error:
			# A previously opted-in page must not render a partial conversion.
			frappe.log_error(title="Dashboard migration", message=f"{doc.workspace}: {error}")
			layouts.write(doc.workspace, layouts.PUBLIC, layouts.changes(doc), enabled=False)
		else:
			layouts.write(doc.workspace, layouts.PUBLIC, layouts.changes(doc), baseline=baseline)


def install():
	provision()
	upgrade_layouts()
	detach()
	for name, block_name in LEGACY_BLOCKS.items():
		if not frappe.db.exists("Custom HTML Block", block_name) or not frappe.db.exists("Workspace", name):
			continue
		if not _stock(frappe.get_doc("Custom HTML Block", block_name), name):
			continue
		if frappe.db.exists("Workspace Custom Block", {"custom_block_name": block_name}) or frappe.db.exists(
			"Workspace", {"content": ["like", f"%{block_name}%"]}
		):
			# Other workspaces may still use a stock block. Keep the document and its
			# roles, switching only the obsolete script to the dashboard renderer.
			frappe.db.set_value(
				"Custom HTML Block",
				block_name,
				"script",
				'frappe.require("dinext-dashboard.bundle.js", () => '
				f"dinext_common.dashboard.embed(root_element, {json.dumps(name)}));",
			)
			continue
		frappe.delete_doc("Custom HTML Block", block_name, ignore_permissions=True)
