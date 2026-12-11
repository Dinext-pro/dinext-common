"""Standard Frappe widget data for approval reports."""

import frappe
from frappe.desk.query_report import get_report_doc, run

from dinext_common.workflow_approval.pending import OPTIONAL_TRANSITIONS_FILTER


def get_filter_values(filters):
	values = frappe.parse_json(filters) if filters else {}
	return values if isinstance(values, dict) else {}


def get_card_scope(filters=None):
	"""Use the same Workflow and source filters in the card and in its report."""
	values = get_filter_values(filters)
	return {
		field: values[field]
		for field in ("workflow", "reference_doctype")
		if values.get(field)
	}


def is_approval_report(report):
	return report.ref_doctype == "Workflow Task" and any(
		field.fieldname == OPTIONAL_TRANSITIONS_FILTER and field.fieldtype == "Check"
		for field in (report.filters or ())
	)


@frappe.whitelist()
def get_chart_data(chart_name: str, filters: str | dict | None = None, **_chart_options):
	chart = frappe.get_doc("Dashboard Chart", chart_name)
	chart.check_permission("read")
	if chart.chart_type != "Custom" or not chart.source:
		frappe.throw(frappe._("Select an approval report source for this chart."))
	report_name = chart.report_name or chart.source
	report = get_report_doc(report_name)
	if report.name != chart.source or not is_approval_report(report):
		frappe.throw(frappe._("Select a source with a matching approval report."))

	# Dashboard Chart sends the complete filter set, including when all filters are cleared.
	values = dict(get_filter_values(chart.filters_json if filters is None else filters))
	values.pop("report_name", None)
	values[OPTIONAL_TRANSITIONS_FILTER] = 0
	result = run(
		report_name, filters=values, ignore_prepared_report=True, are_default_filters=False
	)
	return (result.get("chart") or {}).get("data") or {"labels": [], "datasets": []}
