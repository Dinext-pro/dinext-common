"""Retire only the bundled search report and its obsolete metadata grant."""

import frappe


def execute():
	report = "Portal Search"
	identity = frappe.db.get_value("Report", report, ["module", "is_standard", "ref_doctype", "report_type"])
	if identity != ("Dinext Common", "Yes", "Portal Search Settings", "Script Report"):
		return
	frappe.db.delete("DocShare", {"share_doctype": "Report", "share_name": report, "everyone": 1})
	frappe.delete_doc("Report", report)
