import frappe


def execute():
	frappe.get_doc(
		{"doctype": "Module Def", "module_name": "Dinext Portal", "app_name": "dinext_common"}
	).insert(ignore_permissions=True, ignore_if_duplicate=True)
