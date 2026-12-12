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


def has_approval_chart_permission(doc, ptype=None, user=None, **_kwargs):
	"""Keep the report's access restrictions for native approval Chart Sources."""
	from frappe.core.doctype.custom_role.custom_role import get_custom_allowed_roles

	if ptype not in ("read", "select") or doc.chart_type != "Custom" or not doc.source:
		return None
	if frappe.get_cached_value("Dashboard Chart Source", doc.source, "module") != "Dinext Common":
		return None
	reference_doctype = frappe.get_cached_value("Report", doc.source, "ref_doctype")
	if reference_doctype != "Workflow Task":
		return None
	if not frappe.has_permission(reference_doctype, "report", user=user):
		return False

	roles = set(frappe.get_roles(user))
	for name in {doc.source, doc.report_name or doc.source}:
		report = frappe.get_cached_doc("Report", name)
		if report.disabled:
			return False
		allowed = get_custom_allowed_roles("report", name) or [row.role for row in report.roles]
		if allowed and not roles.intersection(allowed):
			return False
	return None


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
