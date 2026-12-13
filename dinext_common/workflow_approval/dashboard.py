"""Standard Frappe widget data for approval reports."""

from contextvars import ContextVar

import frappe
from frappe.desk.query_report import get_report_doc, run
from frappe.utils import flt

from dinext_common.workflow_approval.pending import OPTIONAL_TRANSITIONS_FILTER

_chart_request = ContextVar("approval_chart_request", default=None)


def is_embedded_chart_request():
	return _chart_request.get() == "embedded"


def uses_configured_report_rows():
	return _chart_request.get() == "report rows"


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
	values = {
		**get_filter_values(chart.filters_json if filters is None else filters),
		**get_filter_values(report.get("custom_filters")),
	}
	values.pop("report_name", None)
	values[OPTIONAL_TRANSITIONS_FILTER] = 0
	uses_report_axes = not chart.use_report_chart and chart.x_field and chart.y_axis
	# Keep Frappe's report, role and Link-filter checks for both forms of chart.
	# Only the server can request an embedded chart without the report table.
	token = _chart_request.set("report rows" if uses_report_axes or report.get("is_custom_report") else "embedded")
	try:
		result = run(
			report_name, filters=values, ignore_prepared_report=True, are_default_filters=False
		)
	finally:
		_chart_request.reset(token)
	if uses_report_axes:
		return _report_axes_data(chart, result)
	return (result.get("chart") or {}).get("data") or {"labels": [], "datasets": []}


def _report_axes_data(chart, result):
	"""Render the fields saved on a migrated Report chart using the filtered report rows."""
	labels = {column["fieldname"]: column["label"] for column in result.get("columns") or ()}
	rows = [row for row in result.get("result") or () if row]
	if result.get("add_total_row"):
		rows = rows[:-1]
	return {
		"labels": [row.get(chart.x_field) for row in rows],
		"datasets": [
			{
				"name": labels.get(axis.y_field) or frappe._(frappe.unscrub(axis.y_field)),
				"values": [flt(row.get(axis.y_field)) for row in rows],
			}
			for axis in chart.y_axis
		],
	}
