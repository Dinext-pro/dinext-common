import frappe


def execute():
	frappe.get_doc(
		{"doctype": "Module Def", "module_name": "Dinext Portal", "app_name": "dinext_common"}
	).insert(ignore_permissions=True, ignore_if_duplicate=True)

	# Frappe can skip an existing Page whose timestamp matches the source.
	for doctype, name in (
		("Page", "dinext-org-chart"),
		("DocType", "Dinext Organization Chart Settings"),
	):
		if frappe.db.get_value(doctype, name, "module") == "Dinext Common":
			frappe.db.set_value(doctype, name, "module", "Dinext Portal", update_modified=False)
			frappe.clear_document_cache(doctype, name)
