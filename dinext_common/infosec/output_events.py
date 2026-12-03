# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import json
import re

import frappe

from dinext_common.infosec.access_events import response_outcome, route_command, selector, suppress_response
from dinext_common.infosec.events import digest
from dinext_common.infosec.journal import get_event
from dinext_common.infosec.recorder import make_event, record_change, record_observation
from dinext_common.infosec.settings import is_enabled

_OUTPUTS = {
	"frappe.utils.print_format.download_pdf": ("download", "PDF"),
	"frappe.utils.print_format.download_multi_pdf": ("download", "PDF"),
	"frappe.utils.print_format.report_to_pdf": ("download", "PDF"),
	"frappe.desk.query_report.export_query": ("export", None),
	"frappe.desk.reportview.export_query": ("export", None),
	"frappe.core.doctype.data_export.exporter.export_data": ("export", None),
}
_FORMATS = {"CSV", "EXCEL", "XLSX", "XLS", "PDF", "ZIP"}
_QUEUED_PDF_JOB = "frappe.utils.print_format._download_multi_pdf"
_PDF_TASK_SUFFIX = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.pdf$")


def output_target(path, params):
	doctype = selector(params.get("doctype") or params.get("dt") or params.get("reference_doctype"))
	name = selector(params.get("name") or params.get("dn"))
	if path.rstrip("/") == "/printview" and doctype and name:
		return doctype, name, "print", "HTML"
	command = route_command(path, params)
	if command not in _OUTPUTS:
		return None
	operation, file_format = _OUTPUTS[command]
	if file_format is None:
		requested = params.get("file_format_type") or params.get("file_type")
		file_format = requested.upper() if isinstance(requested, str) else "FILE"
		if file_format not in _FORMATS:
			file_format = "FILE"
	if report_name := selector(params.get("report_name")):
		return "Report", report_name, operation, file_format
	return doctype or "Report", name, operation, file_format


def capture_request():
	request = getattr(frappe.local, "request", None)
	if request is None or request.method not in {"GET", "POST"}:
		return
	target = output_target(request.path, frappe.form_dict)
	if target and is_enabled():
		frappe.local.infosec_output_target = target
	elif request.path.startswith("/private/files/") and _PDF_TASK_SUFFIX.search(request.path) and is_enabled():
		file_id = selector(frappe.form_dict.get("fid"))
		if file_id and frappe.db.get_value("File", file_id, "file_url") == request.path:
			event = get_event(digest(["system", _pdf_file_key(file_id)]))
			if event:
				frappe.local.infosec_pdf_file = event


def _pdf_file_key(file_id):
	return "pdf-file:" + digest(file_id)


def capture_generated_file(doc, method=None):
	job = getattr(frappe.local, "job", None)
	if not job or job.method != _QUEUED_PDF_JOB or not is_enabled():
		return
	kwargs = job.kwargs
	task_id = selector(kwargs.get("task_id"))
	if not task_id or not doc.is_private or not doc.file_name.endswith(task_id + ".pdf"):
		return
	doctype = selector(kwargs.get("doctype"))
	names = kwargs.get("name")
	if isinstance(names, str):
		try:
			names = json.loads(names)
		except ValueError:
			names = [names]
	name = selector(names[0]) if doctype and isinstance(names, list) and len(names) == 1 else None
	record_change(make_event(
		"output.generated", "success", source="system", external_id=_pdf_file_key(doc.name),
		target_type=doctype or "Print Batch", target_name=name or task_id,
		details={"operation": "download", "format": "PDF", "operation_id": task_id},
	))


def record_output(target, response):
	doctype, name, operation, file_format = target
	outcome = response_outcome(response)
	details = {"operation": operation, "format": file_format}
	if outcome == "success" and (
		response is None
		or (file_format == "HTML" and response.mimetype != "text/html")
		or (file_format != "HTML" and response.mimetype in {"application/json", "text/html"})
	):
		return
	try:
		if outcome != "success":
			record_observation(
				make_event("output.generated", outcome, target_type=doctype, target_name=name, details=details)
			)
			return
		delivery = make_event("output.delivered", "success", target_type=doctype, target_name=name, details=details)
		record_observation(
			make_event(
				"output.generated",
				"success",
				target_type=doctype,
				target_name=name,
				details={**details, "operation_id": delivery.event_id},
			)
		)
		record_observation(delivery)
	except frappe.ValidationError:
		if outcome == "success" and response is not None:
			suppress_response(response)
		return
	response.headers["X-Dinext-Audit-Operation"] = delivery.event_id
	response.headers["Cache-Control"] = "no-store"


def after_request(request, response=None):
	if target := getattr(frappe.local, "infosec_output_target", None):
		record_output(target, response)
	elif generated := getattr(frappe.local, "infosec_pdf_file", None):
		outcome = response_outcome(response)
		try:
			delivered = make_event(
				"output.delivered", outcome, target_type=generated.target_type,
				target_name=generated.target_name, details=generated.details, source="desk",
			)
			record_observation(delivered)
		except frappe.ValidationError:
			if outcome == "success" and response is not None:
				suppress_response(response)
		else:
			if outcome == "success" and response is not None:
				response.headers["X-Dinext-Audit-Operation"] = delivered.event_id
				response.headers["Cache-Control"] = "no-store"
