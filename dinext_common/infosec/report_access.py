"""Close alternate delivery paths around live, permission-checked audit reports."""

import frappe
from frappe import _
from frappe.desk import query_report
from frappe.email.doctype.auto_email_report.auto_email_report import AutoEmailReport

from dinext_common.infosec import journal
from dinext_common.infosec.access_events import request_target, route_command, selector
from dinext_common.infosec.identity import REGISTRY
from dinext_common.infosec.management import authorize, can_read_journal
from dinext_common.infosec.privacy_access import PrivacyAttachmentMixin
from dinext_common.infosec.privacy_export import SubjectExportFileMixin, is_export_attachment
from dinext_common.infosec.recorder import make_event, record_observation
from dinext_common.infosec.workspace import EVENT_DOCTYPES, REPORT_STREAMS, check_desktop_page_access
from dinext_common.workflow_approval.report_access import WorkflowReportAttachment

RAW_DOCTYPES = (
	*EVENT_DOCTYPES, journal.INTAKE, journal.GENERATION, journal.STATE, REGISTRY, "Information Security Snapshot",
)
_PREPARED_METHODS = {
	"frappe.core.doctype.prepared_report.prepared_report.download_attachment": "dn",
	"frappe.core.doctype.prepared_report.prepared_report.enqueue_json_to_csv_conversion": "prepared_report_name",
}


def _protected_report(report_name):
	seen = set()
	while isinstance(report_name, str) and report_name and report_name not in seen:
		seen.add(report_name)
		report = frappe.db.get_value(
			"Report", {"name": report_name}, ["name", "ref_doctype", "reference_report"], as_dict=True,
		)
		if not report:
			break
		if report.name in REPORT_STREAMS or report.ref_doctype in RAW_DOCTYPES:
			return report
		report_name = report.reference_report
	return None


def _record_denial(report_name, operation):
	record_observation(make_event(
		"journal.export" if operation == "export" else "journal.read", "denied",
		target_type="Report", target_name=report_name, details={"operation": operation},
		context={"result_code": "permission_denied"}, target_kind="report", independent_identity=True,
	), force=True)


def _reject_delivery(report_name, operation):
	_record_denial(report_name, operation)
	frappe.throw(_("Open the Information Security workspace to use this audit operation."), frappe.PermissionError)


def _is_live_report(report_name, protected):
	return report_name == protected.name and protected.name in REPORT_STREAMS


def hub_report_access(report_name):
	report = _protected_report(report_name)
	if not report:
		return None
	return _is_live_report(report_name, report) and can_read_journal(REPORT_STREAMS[report.name])


def _authorize_report(report_name):
	report = _protected_report(report_name)
	if not report:
		return False
	frappe.local.audit_private_response = True
	if not _is_live_report(report_name, report):
		# Protected data is served by the standard views. A saved derivative can
		# add columns and reuse filters or stored results outside this projection.
		_reject_delivery(report_name, "report")
	authorize(REPORT_STREAMS[report.name], target_type="Report", target_name=report.name)
	return True


@frappe.whitelist()
def run(
	report_name, filters=None, user=None, ignore_prepared_report=False, custom_columns=None,
	is_tree=False, parent_field=None, are_default_filters=True,
):
	protected = _authorize_report(report_name)
	if protected:
		if custom_columns:
			_reject_delivery(report_name, "custom_columns")
		user = frappe.session.user
		ignore_prepared_report = True
		frappe.local.audit_report_read_invoked = False
	try:
		return query_report.run(
			report_name, filters, user, ignore_prepared_report, custom_columns, is_tree, parent_field,
			are_default_filters,
		)
	except frappe.PermissionError:
		if protected and not frappe.local.audit_report_read_invoked:
			_record_denial(report_name, "report")
		raise


@frappe.whitelist()
def get_report_document(doctype: str, name: str | int):
	from dinext_common.workflow_approval.monitoring import get_report_document as original

	if doctype != "Report" or not _protected_report(name):
		return original(doctype, name)
	_authorize_report(name)
	report = query_report.get_report_doc(name)
	metadata = {
		field: report.get(field)
		for field in ("doctype", "name", "is_standard", "ref_doctype", "report_name", "report_type", "filters")
	}
	if frappe.response.docs is None:
		frappe.response.docs = []
	frappe.response.docs.append(metadata)


@frappe.whitelist()
def get_script(report_name: str):
	protected = _authorize_report(report_name)
	try:
		return query_report.get_script(report_name)
	except frappe.PermissionError:
		if protected:
			_record_denial(report_name, "report")
		raise


@frappe.whitelist()
def export_query():
	report_name = frappe.form_dict.get("report_name")
	if _protected_report(report_name):
		_reject_delivery(report_name, "export")
	return query_report.export_query()


@frappe.whitelist()
def get_print_format_data(print_format: str):
	report_name = frappe.db.get_value("Print Format", print_format, "report")
	if _protected_report(report_name):
		_reject_delivery(report_name, "print")
	return query_report.get_print_format_data(print_format)


@frappe.whitelist()
def get_dashboard_chart(chart_name=None, chart=None, **kwargs):
	from frappe.desk.doctype.dashboard_chart.dashboard_chart import get as original

	supplied = frappe.parse_json(chart) if chart else None
	stored_name = chart_name or (supplied.get("name") if isinstance(supplied, dict) else None)
	stored = frappe.db.get_value(
		"Dashboard Chart", stored_name, ["name", "report_name", "document_type"], as_dict=True,
	) if stored_name else None
	for config in (supplied, stored):
		if isinstance(config, dict) and (
			_protected_report(config.get("report_name")) or config.get("document_type") in RAW_DOCTYPES
		):
			_reject_delivery(config.get("report_name") or config.get("name"), "aggregate")
	return frappe.call(original, chart_name=chart_name, chart=chart, **kwargs)


def require_live_report(doc, method=None):
	if doc.name in REPORT_STREAMS or doc.ref_doctype in RAW_DOCTYPES or _protected_report(doc.reference_report):
		doc.prepared_report = 0
		doc.disable_prepared_report_automation = 1


def reject_prepared_result(doc, method=None):
	if _protected_report(doc.report_name):
		_reject_delivery(doc.report_name, "prepared_report")


def reject_automatic_email(doc, method=None):
	if _protected_report(doc.report):
		_reject_delivery(doc.report, "automatic_email")


class AuditAutoEmailReport(AutoEmailReport):
	def get_report_content(self):
		reject_automatic_email(self)
		return super().get_report_content()


def reject_aggregate(doc, method=None):
	if _protected_report(doc.report_name):
		_reject_delivery(doc.report_name, "aggregate")


def has_prepared_report_permission(doc, ptype="read", user=None, debug=False):
	if ptype in {"read", "select", "report", "export", "print", "email", "share"} and _protected_report(doc.report_name):
		return False


def _prepared_report_name(name):
	return frappe.db.get_value("Prepared Report", name, "report_name") if name else None


def has_report_attachment_permission(doc, ptype="read", user=None, debug=False):
	if doc.attached_to_doctype in RAW_DOCTYPES or is_export_attachment(doc):
		return False
	if doc.attached_to_doctype == "Prepared Report" and _protected_report(_prepared_report_name(doc.attached_to_name)):
		return False
	if doc.attached_to_doctype == "Report" and _protected_report(doc.attached_to_name):
		return False


class AuditReportAttachment(PrivacyAttachmentMixin, SubjectExportFileMixin, WorkflowReportAttachment):
	def is_downloadable(self):
		return has_report_attachment_permission(self) is not False and super().is_downloadable()


def deny_raw_document(doc, ptype=None, user=None, debug=False):
	return False


def deny_raw_query(user=None, doctype=None):
	return "1 = 0"


def guard_native_storage():
	"""Protect native HTTP reads on supported Frappe versions with legacy permission hooks."""
	from dinext_common.infosec.output_events import output_target

	request = getattr(frappe.local, "request", None)
	if request is None:
		return
	params = frappe.form_dict
	target = request_target(request.path, request.method, params)
	if target and target.kind == "DocType" and target.type in RAW_DOCTYPES:
		_reject_delivery(target.type, "raw_storage")
	if target and target.kind == "DocType" and target.type == "Prepared Report" and target.operation != "delete":
		if _protected_report(report_name := _prepared_report_name(target.name)):
			_reject_delivery(report_name, "prepared_report")
	if name_field := _PREPARED_METHODS.get(route_command(request.path, params)):
		if _protected_report(report_name := _prepared_report_name(selector(params.get(name_field)))):
			_reject_delivery(report_name, "prepared_report")
	output = output_target(request.path, params)
	if output and output[0] in RAW_DOCTYPES:
		_reject_delivery(output[0], "export")


def guard_native_route():
	"""Enforce audit scope before another installed app's Desk override can run."""
	request = getattr(frappe.local, "request", None)
	if not request or request.method == "OPTIONS":
		return
	method = route_command(request.path, frappe.form_dict)
	hooks = frappe.get_hooks("override_whitelisted_methods", {})
	export = "frappe.desk.query_report.export_query"
	desktop_page = "frappe.desk.desktop.get_desktop_page"
	if method == export or method in hooks.get(export, []):
		name = frappe.form_dict.get("report_name")
		if _protected_report(name):
			_reject_delivery(name, "export")
	if method == desktop_page or method in hooks.get(desktop_page, []):
		check_desktop_page_access(frappe.form_dict.get("page"))


def set_private_response_headers(request, response=None):
	if response is None:
		return
	method = route_command(request.path, getattr(frappe.local, "form_dict", None) or {}) or ""
	if getattr(frappe.local, "audit_private_response", False) or method.startswith(
		"dinext_common.infosec.management."
	):
		response.headers["Cache-Control"] = "private, no-store"
