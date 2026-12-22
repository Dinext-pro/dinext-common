# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import json
from dataclasses import dataclass
from datetime import datetime

import frappe
from frappe import _

from dinext_common.infosec.identity import deleted_target_context
from dinext_common.infosec.recorder import make_event, record_change, record_observation
from dinext_common.infosec.settings import is_enabled, matches_scope, protected_doctypes

_FORM_METHODS = {
	"frappe.desk.form.load.getdoc": ("name", "read"),
	"frappe.desk.reportview.get": ("", "list"),
	"frappe.desk.reportview.get_list": ("", "list"),
	"frappe.desk.reportview.get_count": ("", "list"),
	"frappe.client.get": ("name", "read"),
	"frappe.client.get_value": ("", "read"),
	"frappe.client.get_list": ("", "list"),
	"frappe.client.get_count": ("", "list"),
	"frappe.client.delete": ("name", "delete"),
	"frappe.client.set_value": ("name", "write"),
	"frappe.desk.form.save.cancel": ("name", "write"),
}
_READS = {"list", "read"}
_MUTATIONS = {"create", "write", "delete"}
_DOCUMENT_METHODS = {
	"run_doc_method", "runserverobj", "frappe.handler.run_doc_method", "frappe.handler.runserverobj",
}


@dataclass(frozen=True)
class Target:
	kind: str
	type: str
	name: str | None
	operation: str
	channel: str


def selector(value):
	if isinstance(value, str) and value and len(value) <= 140 and value.isprintable():
		return value
	return None


def route_command(path, params):
	if command := selector(params.get("cmd")):
		return command
	for prefix in ("/api/method/", "/api/v1/method/"):
		if path.startswith(prefix):
			# The v1 dispatcher accepts a path and uses its first segment.
			return selector(path[len(prefix):].split("/", 1)[0])
	if path.startswith("/api/v2/method/"):
		command = path[len("/api/v2/method/"):].rstrip("/")
		if "/" not in command:
			return selector(command)
	return None


def _exact_record_name(filters, doctype):
	if isinstance(filters, str):
		try:
			filters = json.loads(filters)
		except ValueError:
			return selector(filters)
	if isinstance(filters, dict):
		return selector(filters.get("name"))
	if isinstance(filters, (list, tuple)):
		for condition in filters:
			if not isinstance(condition, (list, tuple)):
				continue
			if len(condition) == 4 and condition[0] == doctype:
				condition = condition[1:]
			if len(condition) == 3 and tuple(condition[:2]) == ("name", "="):
				return selector(condition[2])
	return None


def _document_values(value):
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			return {}
	return value if isinstance(value, dict) else {}


def request_target(path, method, params):
	if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
		return None
	command = route_command(path, params)
	if command in _FORM_METHODS:
		name_field, operation = _FORM_METHODS[command]
		if doctype := selector(params.get("doctype")):
			channel = "rest" if command.startswith("frappe.client.") else "desk"
			name = selector(params.get(name_field)) or _exact_record_name(params.get("filters"), doctype)
			return Target("DocType", doctype, name, operation, channel)
	if command in {"frappe.desk.form.save.savedocs", "frappe.client.insert", "frappe.client.save"}:
		value = _document_values(params.get("doc"))
		if doctype := selector(value.get("doctype")):
			operation = "create" if value.get("__islocal") or command == "frappe.client.insert" else "write"
			channel = "rest" if command.startswith("frappe.client.") else "desk"
			return Target("DocType", doctype, selector(value.get("name")), operation, channel)
	if command in _DOCUMENT_METHODS:
		if path.startswith("/api/v2/") and command == "run_doc_method":
			document = _document_values(params.get("document"))
			if doctype := selector(document.get("doctype")):
				return Target("DocType", doctype, selector(document.get("name")), "read" if method == "GET" else "execute", "rest")
		else:
			document = _document_values(params.get("docs"))
			if doctype := selector(params.get("dt")):
				return Target("DocType", doctype, selector(params.get("dn")) or doctype, "read", "desk")
			if doctype := selector(document.get("doctype")):
				return Target("DocType", doctype, selector(document.get("name")), "read", "desk")
	if command == "frappe.desk.query_report.run" and (name := selector(params.get("report_name"))):
		return Target("Report", name, None, "read", "desk")
	if command == "frappe.desk.desk_page.getpage" and (name := selector(params.get("name"))):
		return Target("Page", name, None, "read", "desk")
	if command:
		return None

	parts = path.strip("/").split("/")
	if parts[0] != "api":
		return None
	parts = parts[1:]
	version = parts.pop(0) if parts and parts[0] in {"v1", "v2"} else "v1"
	if len(parts) < 2 or not (doctype := selector(parts[1])):
		return None
	if version == "v2" and parts[0] == "doctype" and parts[2:] == ["count"] and method == "GET":
		return Target("DocType", doctype, None, "list", "rest")
	if parts[0] != ("document" if version == "v2" else "resource"):
		return None
	name = selector("/".join(parts[2:]))
	operation = {
		"GET": "read" if name else "list",
		"POST": "execute" if name else "create",
		"PATCH": "write",
		"PUT": "write",
		"DELETE": "delete",
	}[method]
	if version == "v2" and len(parts) > 4 and parts[-2] == "method":
		operation = "read" if method == "GET" else "execute"
		name = selector("/".join(parts[2:-2]))
	elif version == "v2" and len(parts) > 3 and parts[-1] == "copy" and method == "GET":
		name = selector("/".join(parts[2:-1]))
	return Target("DocType", doctype, name, operation, "rest")


def response_outcome(response):
	code = getattr(response, "status_code", 500)
	if code in {401, 403, 404}:
		return "denied"
	return "success" if 200 <= code < 400 else "failure"


def suppress_response(response):
	response.direct_passthrough = False
	response.status_code = 503
	response.content_type = "application/json"
	response.set_data(b'{"message":"Security audit is temporarily unavailable."}')
	for header in (
		"Content-Disposition", "Content-Encoding", "Content-Range", "ETag", "Last-Modified", "Location",
		"X-Accel-Redirect", "X-Sendfile",
	):
		response.headers.pop(header, None)
	response.headers["Cache-Control"] = "no-store"
	try:
		response.set_data(frappe.as_json({"message": _("Security audit is temporarily unavailable.")}))
	except Exception:
		pass  # A failure to translate the message must not expose the original response.


def _returned_document_creation(target):
	body = getattr(frappe.local, "response", None) or {}
	docs = body.get("docs")
	document = docs[0] if isinstance(docs, list) and docs else body.get("data") or body.get("message")
	if isinstance(document, dict):
		doctype, name, creation = (document.get(key) for key in ("doctype", "name", "creation"))
	else:
		doctype, name, creation = (getattr(document, key, None) for key in ("doctype", "name", "creation"))
	if doctype == target.type and name == target.name and isinstance(creation, str | datetime):
		return selector(str(creation))
	return None


def record_response(target, response):
	outcome = response_outcome(response)
	try:
		details = {"operation": target.operation, "channel": target.channel}
		kind = target.kind.lower()
		if target.kind == "DocType" and target.name and target.operation != "list":
			kind = "document"
		creation = None
		if outcome == "success" and kind == "document" and target.operation == "read":
			if creation := _returned_document_creation(target):
				details["document_created_at"] = creation
		record_observation(
			make_event(
				"object.access",
				outcome,
				target_type=target.type,
				target_name=target.name or target.type,
				source=target.channel,
				details=details,
				target_kind=kind,
				target_creation=creation,
				response_status=getattr(response, "status_code", None),
				independent_identity=True,
			),
			force=True,
		)
	except Exception:
		if outcome == "success" and response is not None:
			suppress_response(response)
	if response is not None and target.operation in _READS:
		response.headers["Cache-Control"] = "no-store"


def record_document_mutation(doc, method=None):
	target = getattr(frappe.local, "infosec_access_target", None)
	if not target or target.type != doc.doctype or target.operation not in _MUTATIONS:
		return
	operation = "delete" if method == "after_delete" else ("create" if doc.flags.in_insert else "write")
	if target.operation != operation or (target.name and target.name != doc.name and operation != "create"):
		return
	seen = getattr(frappe.local, "infosec_document_mutations", None)
	if seen is None:
		seen = frappe.local.infosec_document_mutations = set()
	key = (doc.doctype, doc.name, operation)
	if key not in seen:
		details = {"operation": operation, "channel": target.channel}
		if doc.creation:
			details["document_created_at"] = str(doc.creation)
		context = deleted_target_context(doc) if operation == "delete" else None
		record_change(make_event(
			"object.access", "success", target_type=doc.doctype, target_name=doc.name, source=target.channel,
			details=details, target_kind="document", target_creation=doc.creation, context=context,
		), force=True)
		seen.add(key)


def after_authentication():
	"""Resolve audit scope after Desk session and REST credentials have been evaluated."""
	request = getattr(frappe.local, "request", None)
	if request is None or getattr(frappe.local, "privacy_matches", None):
		return
	target = request_target(request.path, request.method, frappe.form_dict)
	if target and _is_covered(target):
		frappe.local.infosec_access_target = target


def _is_covered(target):
	return is_enabled() and matches_scope(target.kind, target.type, target.name, target.operation)


def after_request(request, response=None):
	if getattr(frappe.local, "privacy_matches", None):
		return
	target = getattr(frappe.local, "infosec_access_target", None)
	if not target and response_outcome(response) == "denied":
		# Native credential and CSRF failures can precede the authenticated hook.
		candidate = request_target(request.path, request.method, getattr(frappe.local, "form_dict", {}) or {})
		if candidate and _is_covered(candidate):
			target = candidate
	if target:
		writes = getattr(frappe.local, "infosec_document_mutations", None) or ()
		if response_outcome(response) == "success" and any(
			target.type == doctype and target.operation == op for doctype, _, op in writes
		):
			return
		record_response(target, response)


def boot_protected_forms(bootinfo):
	if is_enabled():
		bootinfo.dinext_audit_protected_doctypes = sorted(protected_doctypes())
