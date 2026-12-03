import frappe

from dinext_common.infosec import workspace

PREVIOUS_CARD_ICONS = {
	("DocType", "User Permission"): "lock",
	("Page", "permission-manager"): "lock",
	("Page", "audit-export"): "download",
	("Page", "audit-rotation"): "archive",
}


def execute():
	frappe.db.set_value(
		"Workspace",
		{"name": workspace.WORKSPACE, "icon": "lock"},
		"icon",
		workspace.WORKSPACE_ICON,
		update_modified=False,
	)
	catalog_doctype = "Dinext Workspace Settings"
	for _, element, target, _, _, icon, _ in workspace.CARDS:
		if (element, target) not in PREVIOUS_CARD_ICONS:
			continue
		frappe.db.set_value(
			"Dinext Workspace Settings Item",
			{
				"parent": workspace.WORKSPACE,
				"parenttype": catalog_doctype,
				"parentfield": "items",
				"source_app": "dinext_common",
				"element_type": element,
				"target": target,
				"icon": PREVIOUS_CARD_ICONS[element, target],
			},
			"icon",
			icon,
			update_modified=False,
		)
	frappe.clear_document_cache(catalog_doctype, workspace.WORKSPACE)
