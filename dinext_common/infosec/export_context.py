# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import hmac
from dataclasses import dataclass
from functools import wraps
from threading import Lock

import frappe
from frappe.utils import cint

from dinext_common.infosec.events import packed
from dinext_common.infosec.settings import current_user

QUERY_EXPORT = "frappe.desk.query_report.export_query"
BUILDER_EXPORT = "frappe.desk.reportview.export_query"
DATA_EXPORT = "frappe.core.doctype.data_export.exporter.export_data"
_FORMATS = {"CSV": "CSV", "Excel": "XLSX"}
_REPORT_TYPES = {"Query Report": "query_report", "Script Report": "script_report", "Custom Report": "custom_report"}
_ADAPTER_LOCK = Lock()


def selection_id(report_type, file_format, selection):
	"""Hash the selection within the reporting user's site."""
	config = getattr(frappe.local, "conf", {}) or {}
	key = config.get("encryption_key") or config.get("db_password")
	if not key:
		return None
	try:
		payload = packed([
			"dinext.audit.export.v1", getattr(frappe.local, "site", None), current_user(),
			report_type, file_format, selection,
		])
	except (ValueError, TypeError, RecursionError):
		return None
	return hmac.digest(str(key).encode(), payload.encode(), "sha256").hex()


@dataclass
class ExportObservation:
	command: str
	file_format: str | None
	report_type: str | None = None
	row_count: int | None = None
	selection: str | None = None
	active: bool = False
	report_name: str | None = None
	visible_rows: tuple[int, ...] | None = None
	builder_fields: tuple[str, ...] = ()
	data_exporter: int | None = None
	data_doctype: str | None = None
	data_filters: dict | list | None = None

	@property
	def target_kind(self):
		return "report" if self.command == QUERY_EXPORT else "doctype"

	def context(self, outcome):
		export = {
			"report_type": self.report_type, "format": self.file_format, "selection_id": self.selection,
			"row_count": self.row_count if outcome == "success" else None,
		}
		export = {key: value for key, value in export.items() if value is not None}
		return {"export": export} if export else None


def start_export(command, params):
	if command == QUERY_EXPORT:
		audit = ExportObservation(command, _format(params.get("file_format_type")))
	elif command == BUILDER_EXPORT:
		audit = ExportObservation(command, _format(params.get("file_format_type")), "report_builder")
	elif command == DATA_EXPORT:
		audit = ExportObservation(command, "XLSX" if params.get("file_type") == "Excel" else "CSV", "data_export")
	else:
		return
	_install_adapters(command)
	frappe.local.infosec_export = audit


def _format(value):
	return _FORMATS.get(value) if isinstance(value, str) else None


def _observation(command):
	audit = getattr(frappe.local, "infosec_export", None)
	return audit if audit is not None and audit.command == command else None


def _attach(owner, name, adapter):
	native = getattr(owner, name)
	if getattr(native, "_dinext_export_audit", False) is not True:
		wrapped = adapter(native)
		wrapped._dinext_export_audit = True
		setattr(owner, name, wrapped)


def _install_adapters(command):
	# Frappe has no post-selection hook on these renderers. Install once and only observe
	# the native export entry point selected in this request.
	with _ADAPTER_LOCK:
		if command == QUERY_EXPORT:
			from frappe.desk import query_report

			_attach(query_report, "_export_query", _query_export)
			_attach(query_report, "get_report_doc", _report_document)
			_attach(query_report, "build_xlsx_data", _query_rows)
		elif command == BUILDER_EXPORT:
			from frappe.desk import reportview

			_attach(reportview, "_export_query", _builder_export)
			_attach(reportview, "handle_duration_fieldtype_values", _builder_rows)
		elif command == DATA_EXPORT:
			from frappe.core.doctype.data_export.exporter import DataExporter

			_attach(DataExporter, "build_response", _data_export)
			_attach(DataExporter, "add_data", _data_rows)
			_attach(frappe, "get_list", _data_query)


def _report_document(native):
	@wraps(native)
	def audited(report_name):
		report = native(report_name)
		audit = _observation(QUERY_EXPORT)
		if audit and audit.active and audit.report_name == report_name and audit.report_type is None:
			audit.report_type = (
				"custom_report" if report.get("custom_report") else _REPORT_TYPES.get(report.report_type)
			)
		return report

	return audited


def _query_rows(native):
	@wraps(native)
	def audited(data, visible_idx, include_indentation, include_filters=False, *args, **kwargs):
		table, column_widths = native(data, visible_idx, include_indentation, include_filters, *args, **kwargs)
		audit = _observation(QUERY_EXPORT)
		if audit and audit.active:
			header_rows = 1
			if cint(include_filters) and data.filters:
				# Native output has a row per nonempty filter, a separator, then column labels.
				header_rows += 1 + sum(bool(value) for value in data.filters.values())
			audit.row_count = len(table) - header_rows
			# Frappe can ignore the supplied mask based on its original length.
			# The rendered body tells us whether all authorized rows were emitted.
			audit.visible_rows = None
			if audit.row_count != len(data.result):
				requested = set(visible_idx)
				audit.visible_rows = tuple(index for index in range(len(data.result)) if index in requested)
		return table, column_widths

	return audited


def _builder_rows(native):
	@wraps(native)
	def audited(doctype, data, fields):
		table = native(doctype, data, fields)
		audit = _observation(BUILDER_EXPORT)
		if audit and audit.active:
			audit.row_count = len(table) - 1  # The native table starts with its column labels.
			audit.builder_fields = tuple(fields)
		return table

	return audited


def _report_export(native, command, normalize):
	@wraps(native)
	def audited(form_params, csv_params, populate_response=True):
		audit = _observation(command)
		if audit is None or audit.active or not populate_response:
			return native(form_params, csv_params, populate_response)
		params = form_params.copy()
		if isinstance(params.get("filters"), dict):
			# Native prepared-report handling may extract its record ID from this dictionary.
			params["filters"] = params["filters"].copy()
		audit.file_format = _format(params.get("file_format_type"))
		audit.report_name = params.get("report_name")
		audit.active = True
		try:
			result = native(form_params, csv_params, populate_response)
			if audit.row_count is not None and audit.file_format and audit.report_type:
				try:
					selection = normalize(params, audit)
					selection["language"] = getattr(frappe.local, "lang", None)
					if audit.file_format == "CSV":
						selection["csv"] = csv_params
					audit.selection = selection_id(audit.report_type, audit.file_format, selection)
				except (ValueError, TypeError, RecursionError):
					# A selection reference is optional when the native inputs cannot be encoded.
					pass
			return result
		finally:
			audit.active = False

	return audited


def _query_export(native):
	return _report_export(native, QUERY_EXPORT, _query_selection)


def _query_selection(params, audit):
	include_filters = bool(cint(params.get("include_filters")))
	return {
		"report": audit.report_name,
		"filters": frappe.parse_json(params.get("filters")) or [],
		"filter_legend": (params.get("applied_filters") or None) if include_filters else None,
		"columns": frappe.parse_json(params.get("custom_columns")) or [],
		"visible_rows": audit.visible_rows,
		"indentation": bool(cint(params.get("include_indentation"))),
		"hidden_columns": bool(cint(params.get("include_hidden_columns"))),
	}


def _builder_export(native):
	return _report_export(native, BUILDER_EXPORT, _builder_selection)


def _conditions(value):
	if isinstance(value, list):
		try:
			return sorted(value, key=packed)
		except (ValueError, TypeError, RecursionError):
			pass
	return value or []


def _builder_selection(params, audit):
	filters = params.get("filters")
	if selected := params.get("selected_items"):
		filters = {"name": ["in", sorted(set(frappe.parse_json(selected)), key=packed)]}
	return {
		"doctype": params.get("doctype"),
		"fields": audit.builder_fields,
		"filters": _conditions(filters),
		"or_filters": _conditions(params.get("or_filters")),
		"docstatus": params.get("docstatus") or [],
		"group_by": params.get("group_by"),
		"order_by": params.get("order_by"),
		"start": cint(params.get("start") or params.get("limit_start")),
		"limit": cint(params.get("limit") or params.get("page_length")) or None,
		"distinct": bool(params.get("distinct")),
		"with_childnames": bool(params.get("with_childnames")),
		"parent_doctype": params.get("parent_doctype"),
		"reference_doctype": params.get("reference_doctype") or params.get("doctype"),
		"totals": params.get("add_totals_row") == "1",
		"translate": params.get("translate_values") == "1",
	}


def _data_export(native):
	@wraps(native)
	def audited(exporter):
		audit = _observation(DATA_EXPORT)
		if audit is None or audit.active:
			return native(exporter)
		audit.file_format = "XLSX" if exporter.file_type == "Excel" else "CSV"
		audit.data_exporter = id(exporter)
		audit.active = True
		try:
			result = native(exporter)
			if audit.row_count is not None:
				audit.selection = selection_id(audit.report_type, audit.file_format, {
					"doctype": exporter.doctype, "parent": exporter.parent_doctype,
					"records": exporter.docs_to_export, "filters": _conditions(audit.data_filters),
					"columns": exporter.columns, "child_tables": getattr(exporter, "child_doctypes", []),
					"with_data": bool(exporter.with_data), "template": bool(exporter.template),
					"column_metadata": not exporter.export_without_column_meta,
					"language": getattr(frappe.local, "lang", None),
				})
			return result
		finally:
			audit.active = False
			audit.data_exporter = None
			audit.data_filters = None

	return audited


def _data_rows(native):
	@wraps(native)
	def audited(exporter):
		audit = _observation(DATA_EXPORT)
		if not (audit and audit.active and audit.data_exporter == id(exporter)):
			return native(exporter)
		row_count = 0
		write = exporter.writer.writerow

		def count_row(row):
			nonlocal row_count
			write(row)
			row_count += 1

		exporter.writer.writerow = count_row
		audit.data_doctype = exporter.doctype
		try:
			result = native(exporter)
		finally:
			audit.data_doctype = None
			exporter.writer.writerow = write
		audit.row_count = row_count
		return result

	return audited


def _data_query(native):
	@wraps(native)
	def audited(doctype, *args, **kwargs):
		audit = _observation(DATA_EXPORT)
		if audit and audit.active and audit.data_doctype == doctype and kwargs.get("fields") == ["*"]:
			# This is the parent query, with the native owner condition when needed.
			audit.data_doctype = None
			result = native(doctype, *args, **kwargs)
			audit.data_filters = kwargs.get("filters")
			return result
		return native(doctype, *args, **kwargs)

	return audited
