# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import json
import re
from dataclasses import dataclass, field
from functools import wraps
from http import HTTPStatus
from threading import Lock
from uuid import uuid4

import frappe
from frappe import _
from frappe.desk import query_report
from frappe.utils import print_format

from dinext_common.infosec.access_events import response_outcome, route_command, selector, suppress_response
from dinext_common.infosec.events import digest
from dinext_common.infosec.journal import get_event
from dinext_common.infosec.recorder import make_event, record_change, record_observation, session_reference
from dinext_common.infosec.settings import is_enabled

_REPORT_PDF = "frappe.utils.print_format.report_to_pdf"
_MULTI_PDF = "frappe.utils.print_format.download_multi_pdf"
_MULTI_PDF_ASYNC = "frappe.utils.print_format.download_multi_pdf_async"
_OUTPUTS = {
	"frappe.utils.print_format.download_pdf": ("download", "PDF"),
	_MULTI_PDF: ("download", "PDF"),
	_MULTI_PDF_ASYNC: ("download", "PDF"),
	_REPORT_PDF: ("download", "PDF"),
	"frappe.desk.query_report.export_query": ("export", None),
	"frappe.desk.reportview.export_query": ("export", None),
	"frappe.core.doctype.data_export.exporter.export_data": ("export", None),
}
_FORMATS = {"CSV", "EXCEL", "XLSX", "XLS", "PDF", "ZIP"}
_QUEUED_PDF_JOB = "frappe.utils.print_format._download_multi_pdf"
_PDF_TASK_SUFFIX = re.compile(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?:[a-z0-9]{6})*\.pdf\Z")
_PRINT_ADAPTER_LOCK = Lock()
_PDF_COMMANDS = {
	f"{__name__}.{command.rsplit('.', 1)[-1]}": command
	for command in (_REPORT_PDF, _MULTI_PDF, _MULTI_PDF_ASYNC)
}


@dataclass
class PdfBatch:
	task_id: str
	session_id: str | None
	items: list[tuple[str | None, str | None, str, int]] = field(default_factory=list)
	rendering: bool = False
	file_recorded: bool = False

	@property
	def details(self):
		return {"operation": "download", "format": "PDF", "operation_id": self.task_id}


def output_target(path, params):
	doctype = selector(params.get("doctype") or params.get("dt") or params.get("reference_doctype"))
	name = selector(params.get("name") or params.get("dn"))
	if path.rstrip("/") == "/printview" and doctype and name:
		return doctype, name, "print", "HTML"
	command = route_command(path, params)
	command = _PDF_COMMANDS.get(command, command)
	if command not in _OUTPUTS:
		return None
	operation, file_format = _OUTPUTS[command]
	if command == _REPORT_PDF:
		return "HTML Render", None, operation, file_format
	if file_format is None:
		requested = params.get("file_format_type") or params.get("file_type")
		file_format = requested.upper() if isinstance(requested, str) else "FILE"
		if file_format not in _FORMATS:
			file_format = "FILE"
	if command == "frappe.desk.query_report.export_query":
		return "Report", selector(params.get("report_name")), operation, file_format
	return doctype or "Report", name, operation, file_format


def capture_request():
	request = getattr(frappe.local, "request", None)
	if request is None or request.method not in {"GET", "POST"}:
		return
	target = output_target(request.path, frappe.form_dict)
	if target and is_enabled():
		frappe.local.infosec_output_target = target
	elif request.path.startswith("/private/files/") and request.path.lower().endswith(".pdf") and is_enabled():
		file_id = selector(frappe.form_dict.get("fid"))
		if file_id:
			filename = frappe.db.get_value("File", {"name": file_id, "file_url": request.path}, "file_name")
		else:
			from frappe.core.doctype.file.utils import find_file_by_url

			file = find_file_by_url(request.path)
			file_id, filename = (file.name, file.file_name) if file else (None, None)
		if file_id and _pdf_task_id(filename):
			event = get_event(digest(["system", _pdf_file_key(file_id)]))
			if event:
				frappe.local.infosec_pdf_file = event


def _pdf_file_key(file_id):
	return "pdf-file:" + digest(file_id)


def _pdf_task_id(filename):
	match = _PDF_TASK_SUFFIX.search(filename or "")
	return match[1] if match else None


@frappe.whitelist()
def report_to_pdf(html: str, orientation: str = "Landscape", report_name: str | None = None):
	if report_name is not None:
		from dinext_common.infosec.report_access import _protected_report, _reject_delivery

		if not selector(report_name):
			raise frappe.ValidationError(_("Invalid audit text value."))
		if _protected_report(report_name):
			_reject_delivery(report_name, "print")
		report = query_report.get_report_doc(report_name)
		if getattr(frappe.local, "infosec_output_target", None):
			identity = report.get("custom_report") or report.name
			frappe.local.infosec_output_target = ("Report", identity, "download", "PDF")
	return print_format.report_to_pdf(html, orientation)


def _audit_enabled():
	if getattr(frappe.local, "request", None) is not None:
		return bool(getattr(frappe.local, "infosec_output_target", None))
	return is_enabled()


def _guard_batch(doctype):
	from dinext_common.infosec.report_access import RAW_DOCTYPES, _reject_delivery

	for target in doctype if isinstance(doctype, dict) else (doctype,):
		if target in RAW_DOCTYPES:
			_reject_delivery(target, "raw_storage")


def _current_session_reference():
	return session_reference(getattr(getattr(frappe.local, "session", None), "sid", None))


def _install_print_adapter():
	# The native batch swallows individual render failures. Observe its renderer only inside a batch.
	with _PRINT_ADAPTER_LOCK:
		native = frappe.get_print
		if getattr(native, "_dinext_batch_audit", False) is True:
			return

		@wraps(native)
		def audited(doctype=None, name=None, *args, **kwargs):
			batch = getattr(frappe.local, "infosec_pdf_render", None)
			output = kwargs.get("output")
			if not batch or batch.rendering or not kwargs.get("as_pdf") or output is None:
				return native(doctype, name, *args, **kwargs)
			pages = len(output.pages)
			batch.rendering = True
			outcome = "failure"
			try:
				result = native(doctype, name, *args, **kwargs)
				if len(output.pages) > pages:
					outcome = "success"
				return result
			except (frappe.PermissionError, frappe.DoesNotExistError):
				outcome = "denied"
				raise
			finally:
				batch.items.append((selector(doctype), selector(name), outcome, len(output.pages) - pages))
				batch.rendering = False

		audited._dinext_batch_audit = True
		frappe.get_print = audited


def _run_batch(batch, *args, **kwargs):
	_install_print_adapter()
	previous = getattr(frappe.local, "infosec_pdf_render", None)
	frappe.local.infosec_pdf_render = batch
	try:
		return print_format._download_multi_pdf(*args, **kwargs)
	finally:
		frappe.local.infosec_pdf_render = previous


@frappe.whitelist()
def download_multi_pdf(
	doctype: str | dict[str, list[str]], name: str | list[str], format: str | None = None,
	no_letterhead: bool = False, letterhead: str | None = None, options: str | None = None,
):
	_guard_batch(doctype)
	if not _audit_enabled():
		return print_format.download_multi_pdf(doctype, name, format, no_letterhead, letterhead, options)
	batch = frappe.local.infosec_pdf_batch = PdfBatch(uuid4().hex, _current_session_reference())
	frappe.local.infosec_output_target = ("Print Batch", batch.task_id, "download", "PDF")
	return _run_batch(batch, doctype, name, format, no_letterhead, letterhead, options)


@frappe.whitelist()
def download_multi_pdf_async(
	doctype: str | dict[str, list[str]], name: str | list[str], format: str | None = None,
	no_letterhead: bool = False, letterhead: str | None = None, options: str | None = None,
):
	_guard_batch(doctype)
	if not _audit_enabled():
		return print_format.download_multi_pdf_async(doctype, name, format, no_letterhead, letterhead, options)
	task_id = str(uuid4())
	count = sum(len(names) for names in doctype.values()) if isinstance(doctype, dict) else len(json.loads(name))
	frappe.enqueue(
		run_queued_pdf_batch, doctype=doctype, name=name, task_id=task_id, format=format,
		no_letterhead=no_letterhead, letterhead=letterhead, options=options,
		audit_session=_current_session_reference(), queue="long" if count > 20 else "short",
	)
	frappe.local.response["http_status_code"] = HTTPStatus.CREATED
	return {"task_id": task_id}


def run_queued_pdf_batch(*, task_id, audit_session, **print_options):
	batch = PdfBatch(task_id, audit_session)
	_run_batch(batch, task_id=task_id, **print_options)
	if not batch.file_recorded:
		raise frappe.ValidationError(_("Audit storage is unavailable."))


def _record_batch_items(batch, record, source):
	for index, (doctype, name, outcome, pages) in enumerate(batch.items):
		record(make_event(
			"output.generated", outcome, source=source, external_id=f"pdf-item:{batch.task_id}:{index}",
			target_type=doctype or "Print Batch", target_name=name or batch.task_id,
			session_id=batch.session_id, details=batch.details | {"count": pages},
		), force=True)


def capture_generated_file(doc, method=None):
	if batch := getattr(frappe.local, "infosec_pdf_render", None):
		if not batch.rendering and doc.is_private and _pdf_task_id(doc.file_name) == batch.task_id:
			_record_batch_items(batch, record_change, "system")
			record_change(make_event(
				"output.generated", "success", source="system", external_id=_pdf_file_key(doc.name),
				target_type="Print Batch", target_name=batch.task_id, session_id=batch.session_id, details=batch.details,
			), force=True)
			batch.file_recorded = True
		return
	job = getattr(frappe.local, "job", None)
	if not job or job.method != _QUEUED_PDF_JOB or not is_enabled():
		return
	kwargs = job.kwargs
	task_id = selector(kwargs.get("task_id"))
	if not task_id or not doc.is_private or _pdf_task_id(doc.file_name) != task_id:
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
	), force=True)


def record_output(target, response, *, batch=None):
	doctype, name, operation, file_format = target
	outcome = response_outcome(response)
	details = batch.details if batch else {"operation": operation, "format": file_format}
	if outcome == "success" and (
		response is None
		or (file_format == "HTML" and response.mimetype != "text/html")
		or (file_format != "HTML" and response.mimetype in {"application/json", "text/html"})
	):
		return
	try:
		if batch:
			_record_batch_items(batch, record_observation, "desk")
		if outcome != "success":
			record_observation(
				make_event("output.generated", outcome, target_type=doctype, target_name=name, details=details), force=True,
			)
			return
		delivery = make_event("output.delivered", "success", target_type=doctype, target_name=name, details=details)
		record_observation(
			make_event(
				"output.generated",
				"success",
				target_type=doctype,
				target_name=name,
				details=details | {"operation_id": details.get("operation_id", delivery.event_id)},
			), force=True,
		)
		record_observation(delivery, force=True)
	except Exception:
		if outcome == "success" and response is not None:
			suppress_response(response)
		return
	response.headers["X-Dinext-Audit-Operation"] = delivery.event_id
	response.headers["Cache-Control"] = "no-store"


def after_request(request, response=None):
	if target := getattr(frappe.local, "infosec_output_target", None):
		record_output(target, response, batch=getattr(frappe.local, "infosec_pdf_batch", None))
	elif generated := getattr(frappe.local, "infosec_pdf_file", None):
		outcome = response_outcome(response)
		try:
			delivered = make_event(
				"output.delivered", outcome, target_type=generated.target_type,
				target_name=generated.target_name, details=generated.details, source="desk",
			)
			record_observation(delivered, force=True)
		except Exception:
			if outcome == "success" and response is not None:
				suppress_response(response)
		else:
			if outcome == "success" and response is not None:
				response.headers["X-Dinext-Audit-Operation"] = delivered.event_id
				response.headers["Cache-Control"] = "no-store"
