import frappe

from dinext_common.infosec import workspace

PREVIOUS_DESCRIPTIONS = {
	("Report", "Application Audit Journal"): "Investigate application activity and access decisions.",
	("Report", "Administrative Audit Journal"): "Review changes to accounts, permissions and security settings.",
	("Page", "audit-snapshots"): "Open a preserved document and its version history by snapshot ID.",
	("DocType", "User"): "",
	("DocType", "Role"): "",
	("DocType", "Role Profile"): "",
	("DocType", "User Permission"): "",
	("Page", "permission-manager"): "",
	("DocType", "Permission Inspector"): "",
	("Report", "Permitted Documents For User"): "",
	("DocType", "Information Security Settings"): (
		"Configure audit coverage, sources, retention and integrity checks."
	),
	("DocType", "System Settings"): "",
	("URL", "/app/dinext-workspace-settings/Information%20Security"): (
		"Edit the sections, order and visibility of workspace cards."
	),
	("Page", "audit-export"): "Download an authorized selection of audit events.",
	("Page", "audit-rotation"): "Check journal storage and request archival of a generation.",
}


def execute():
	catalog_doctype = "Dinext Workspace Settings"
	card_doctype = "Dinext Workspace Settings Item"
	rows = frappe.db.get_values(
		card_doctype,
		{
			"parent": workspace.WORKSPACE,
			"parenttype": catalog_doctype,
			"parentfield": "items",
			"source_app": "dinext_common",
		},
		["name", "element_type", "target", "description"],
		as_dict=True,
		for_update=True,
	)
	descriptions = {
		(element, target): description for _, element, target, _, description, _, _ in workspace.CARDS
	}
	for row in rows:
		key = (row.element_type, row.target)
		if key not in descriptions or PREVIOUS_DESCRIPTIONS.get(key) != (row.description or ""):
			continue
		if descriptions[key] != row.description:
			frappe.db.set_value(card_doctype, row.name, "description", descriptions[key], update_modified=False)
	frappe.clear_document_cache(catalog_doctype, workspace.WORKSPACE)
