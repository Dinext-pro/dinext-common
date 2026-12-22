import frappe
from frappe.desk.form.load import getdoc
from frappe.desk.query_report import get_report_doc

REPORT_ONLY_METADATA = {"Approval Monitoring", "My Approvals", "My Approval History"}


def permits_report_only_metadata(report):
	return (
		report.name in REPORT_ONLY_METADATA
		and report.is_standard == "Yes"
		and report.module == "Dinext Common"
		and report.ref_doctype == "Workflow Task"
		and report.report_type == "Script Report"
	)


@frappe.whitelist()
def get_report_document(doctype: str, name: str | int):
	if doctype != "Report" or name not in REPORT_ONLY_METADATA:
		return getdoc(doctype, name)
	try:
		report = frappe.get_doc("Report", name)
	except frappe.DoesNotExistError:
		return getdoc(doctype, name)
	if report.has_permission("read") or not permits_report_only_metadata(report):
		return getdoc(doctype, name)

	# Desk loads metadata before running a report, even for users with report-only access.
	report = get_report_doc(name)
	metadata = {
		field: report.get(field)
		for field in ("doctype", "name", "is_standard", "ref_doctype", "report_name", "report_type", "filters")
	}
	if frappe.response.docs is None:
		frappe.response.docs = []
	frappe.response.docs.append(metadata)
