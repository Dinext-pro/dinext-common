"""Consent admission and minimized evidence for configured HTTP resources."""

import json
import re
from html import escape
from urllib.parse import unquote
from dataclasses import dataclass

import frappe
from frappe import _
from frappe.utils import cint

from dinext_common.infosec import privacy_settings
from dinext_common.infosec.access_events import request_target, route_command, selector, suppress_response

RESOURCE = "Privacy Resource"
_FILE_SOURCES = "custom_privacy_print_sources"
_INDEX = "dinext_privacy_resource_index"
_REQUEST_INDEX = "dinext_enabled_privacy_request_index"
_KEY = re.compile(r"[a-z][a-z0-9_-]{0,47}\Z")
_FIELD = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*\Z")
_WEBSITE = re.compile(r"/(?:[a-zA-Z0-9_-]+|\{name\})(?:/(?:[a-zA-Z0-9_-]+|\{name\}))*\Z")
_RPC = re.compile(r"(?:[a-zA-Z_]\w*\.)+[a-zA-Z_]\w*\Z")
_ALWAYS_PATHS = {
	privacy_settings.CONSENT_PAGE, privacy_settings.DOWNLOAD_PAGE, privacy_settings.DESK_PAGE,
	*privacy_settings.NATIVE_REQUEST_PATHS, "/logout", "/login",
}
_ALWAYS_METHODS = {
	"logout", "login", "frappe.handler.logout", "frappe.auth.logout",
	"dinext_common.infosec.privacy_consent.set_decision",
	"dinext_common.infosec.personal_data.get_summary",
	"dinext_common.infosec.personal_data.set_consent_reminder",
	"dinext_common.infosec.personal_data.get_consent_history",
	"dinext_common.infosec.personal_data.get_consent_terms",
}
_FILE_DOWNLOADS = {"download_file", "frappe.handler.download_file", "frappe.core.doctype.file.file.download_file"}
_PDFS = {
	f"{package}.{fn}" for package in ("frappe.utils.print_format", "dinext_common.infosec.output_events")
	for fn in ("download_pdf", "download_multi_pdf", "download_multi_pdf_async")
}
_NATIVE_JSON = {
	"frappe.desk.form.load.getdoc", "frappe.desk.reportview.get", "frappe.desk.reportview.get_list",
	"frappe.client.get", "frappe.client.get_value", "frappe.client.get_list",
}
_WEBFORM = "frappe.website.doctype.web_form.web_form."
_WEBFORM_OPERATIONS = {
	_WEBFORM + "get_web_form_list": ("web_form", "list"),
	_WEBFORM + "accept": ("web_form", "write"),
	_WEBFORM + "delete": ("web_form_name", "delete"),
	_WEBFORM + "delete_multiple": ("web_form_name", "delete"),
}
_IMPORT_TEMPLATE = "frappe.core.doctype.data_import.data_import.download_template"
_BUILDER_JOB = "frappe.desk.reportview.run_report_view_export_job"


@dataclass(frozen=True)
class Match:
	resource: object
	operation: str
	channel: str
	evidence_kind: str
	record_name: str | None = None


def _load_index():
	# Configuration lookup is an application service read, independent of visitor Desk permissions.
	rules = frappe.get_all(RESOURCE, filters={"enabled": 1}, fields=[
		"name", "personal_data_source", "protect_native", "website_route", "rpc_method", "operation",
	], order_by="name")
	if rules:
		source_names = list({rule.personal_data_source for rule in rules})
		doctypes = dict(frappe.get_all("Personal Data Source", filters={"name": ["in", source_names]},
			fields=["name", "source_doctype"], as_list=True))
		native_types = {doctypes.get(rule.personal_data_source) for rule in rules if rule.protect_native} - {None}
		form_routes = {}
		if native_types:
			for row in frappe.get_all("Web Form", filters={
				"doc_type": ["in", sorted(native_types)], "published": 1,
			}, fields=["doc_type", "route"]):
				if row.route:
					form_routes.setdefault(row.doc_type, []).append("/" + row.route.strip("/"))
		overrides = frappe.get_hooks("override_whitelisted_methods", default={})
		for rule in rules:
			rule.source_doctype = doctypes.get(rule.personal_data_source)
			rule.web_form_routes = form_routes.get(rule.source_doctype, []) if rule.protect_native else []
			rule.rpc_aliases = [key for key, methods in overrides.items() if methods and methods[-1] == rule.rpc_method]
	return rules


def resource_index():
	return frappe.cache.get_value(_INDEX, generator=_load_index)


def invalidate_resources(doc=None, method=None):
	keys = (_INDEX, _REQUEST_INDEX)
	frappe.cache.delete_value(keys)
	frappe.db.after_commit.add(lambda: frappe.cache.delete_value(keys))
	frappe.db.after_rollback.add(lambda: frappe.cache.delete_value(keys))


def _require_private_files(doctype):
	if not doctype:
		return
	public = frappe.db.exists("File", {"attached_to_doctype": doctype, "is_private": 0, "is_folder": 0})
	if not public and frappe.get_meta("File").has_field(_FILE_SOURCES):
		provenance = frappe.get_all("File", filters={"is_private": 0, _FILE_SOURCES: ["is", "set"]}, pluck=_FILE_SOURCES)
		public = any(doctype in json.loads(item) for item in provenance)
	if public:
		raise frappe.ValidationError(_("Make existing attachments private before protecting this document type."))


def validate_source(doc, method=None):
	if doc.has_value_changed("source_doctype") and frappe.db.exists(
		RESOURCE, {"personal_data_source": doc.name, "enabled": 1, "protect_native": 1}
	):
		_require_private_files(doc.source_doctype)


def validate_activation(doc, method=None):
	if cint(doc.enable_privacy_controls) and doc.has_value_changed("enable_privacy_controls"):
		for doctype in {r.source_doctype for r in _load_index() if r.protect_native}:
			_require_private_files(doctype)


def install_file_field():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields({"File": [{
		"fieldname": _FILE_SOURCES, "label": "Protected Print Document Types", "fieldtype": "Small Text",
		"hidden": 1, "read_only": 1, "no_copy": 1, "insert_after": "attached_to_doctype",
	}]})


def is_protected_print_file(doc):
	fields = getattr(doc, "get", None)
	if not fields:
		return False
	value = fields(_FILE_SOURCES)
	return isinstance(value, str) and any(_private_type(dt) for dt in json.loads(value))


def _private_type(doctype):
	from dinext_common.infosec.privacy_settings import resources_enabled

	return bool(doctype and resources_enabled() and any(
		r.protect_native and r.source_doctype.casefold() == doctype.casefold() for r in resource_index()
	))


def _check_private(doc, *, inserting=False):
	if cint(doc.is_folder):
		return
	is_public = not cint(doc.is_private)
	if inserting and doc.file_url:
		is_public = not unquote(doc.file_url).startswith("/private/")
	if is_public and (_private_type(doc.attached_to_doctype) or is_protected_print_file(doc)):
		raise frappe.ValidationError(_("Attachments to this protected document type must be private."))


class PrivacyAttachmentMixin:
	def before_insert(self):
		# A caller cannot set or discard generated provenance via REST. The queued renderer binds
		# the source types on the request-local context for the native File insert only.
		self.set(_FILE_SOURCES, None)
		if self.file_url and unquote(self.file_url).startswith("/private/files/"):
			from dinext_common.infosec.privacy_settings import resources_enabled

			if resources_enabled():
				inherited = sorted(attachment_doctypes({"file_url": unquote(self.file_url)}))
				self.set(_FILE_SOURCES, json.dumps(inherited) if inherited else None)
		job = getattr(frappe.local, "job", None)
		if job and job.method in {
			"frappe.utils.print_format._download_multi_pdf", "dinext_common.infosec.output_events.run_queued_pdf_batch",
		}:
			kwargs = job.kwargs
			task = kwargs.get("task_id")
			if task and (self.file_name or "").endswith(f"{task}.pdf"):
				types = _json(kwargs.get("doctype"))
				types = list(types) if isinstance(types, dict) else [types]
				self.set(_FILE_SOURCES, json.dumps([dt for dt in types if isinstance(dt, str)]))
		_check_private(self, inserting=True)
		return super().before_insert()

	def validate(self):
		before = self.get_doc_before_save()
		if before:
			previous = set(json.loads(before.get(_FILE_SOURCES) or "[]"))
			if before.attached_to_doctype != self.attached_to_doctype and _private_type(before.attached_to_doctype):
				previous.add(before.attached_to_doctype)
			self.set(_FILE_SOURCES, json.dumps(sorted(previous)) if previous else None)
			if before.is_private and not cint(self.is_private) and before.file_url:
				if any(_private_type(dt) for dt in attachment_doctypes({"file_url": before.file_url})):
					raise frappe.ValidationError(_("Attachments to this protected document type must be private."))
		_check_private(self)
		return super().validate()


def validate_resource(doc):
	from dinext_common.infosec.privacy_consent import require_manager

	require_manager()
	if not _KEY.fullmatch(doc.resource_key or "") or (not doc.is_new() and doc.name != doc.resource_key):
		raise frappe.ValidationError(_("Use a permanent lowercase identifier for this privacy resource."))
	if not any((doc.website_route, doc.rpc_method, cint(doc.protect_native))):
		raise frappe.ValidationError(_("Select a document type channel, website route or registered method."))
	if doc.website_route and (
		not _WEBSITE.fullmatch(doc.website_route) or doc.website_route.count("{name}") > 1
		or doc.website_route.split("/")[1] in {"api", "assets", "files", "private"}
		or doc.website_route in _ALWAYS_PATHS
	):
		raise frappe.ValidationError(_("Enter an absolute website route with at most one {name} segment."))
	if doc.rpc_method:
		if not _RPC.fullmatch(doc.rpc_method) or _is_exempt_method(doc.rpc_method):
			raise frappe.ValidationError(_("Select an installed whitelisted server method."))
		try:
			method = frappe.get_attr(frappe.override_whitelisted_method(doc.rpc_method))
		except (ImportError, AttributeError, frappe.AppNotInstalledError):
			method = None
		if method not in frappe.whitelisted:
			raise frappe.ValidationError(_("Select an installed whitelisted server method."))
	if cint(doc.enabled) and cint(doc.protect_native):
		_require_private_files(frappe.db.get_value("Personal Data Source", doc.personal_data_source, "source_doctype"))


def _is_exempt_method(command):
	return command in _ALWAYS_METHODS or bool(command and command.startswith("dinext_common.infosec.privacy_export."))


def _json(value):
	if isinstance(value, str):
		try:
			return json.loads(value)
		except ValueError:
			pass
	return value


def attachment_doctypes(filters):
	# Native permission checks still run in the actual File handler. Identify all bindings so shared bytes
	# cannot be released through a second File row without the applicable consent.
	if "name" in filters:
		urls = frappe.get_all("File", filters=filters, pluck="file_url")
		if not urls:
			return set()
		filters = {"file_url": ["in", urls]}
	rows = frappe.get_all("File", filters=filters, fields=["attached_to_doctype", _FILE_SOURCES])
	types = {row.attached_to_doctype for row in rows if row.attached_to_doctype}
	for row in rows:
		if saved := row.get(_FILE_SOURCES):
			types.update(json.loads(saved))
	return types


def guard_queued_print(method=None, kwargs=None, **ignore):
	if method == _BUILDER_JOB:
		doctype = (kwargs or {}).get("form_params", {}).get("doctype")
		if doctype:
			_guard_background_export(doctype)
		return
	if method not in {"frappe.utils.print_format._download_multi_pdf", "dinext_common.infosec.output_events.run_queued_pdf_batch"}:
		return
	from dinext_common.infosec.privacy_consent import enforce_consent
	from dinext_common.infosec.privacy_settings import resources_enabled

	if resources_enabled():
		types = _json((kwargs or {}).get("doctype"))
		types = {str(dt).casefold() for dt in (types if isinstance(types, dict) else [types])}
		for rule in resource_index():
			if rule.protect_native and rule.source_doctype.casefold() in types:
				enforce_consent(rule.name)


def _guard_background_export(doctype):
	from dinext_common.infosec.privacy_settings import resources_enabled

	if resources_enabled() and any(
		rule.protect_native and rule.source_doctype == doctype for rule in resource_index()
	):
		raise frappe.PermissionError(_("Export this protected list without background delivery."))


def _native_channels(path, method, params, command, types):
	from dinext_common.infosec.export_context import BUILDER_EXPORT, DATA_EXPORT
	from dinext_common.infosec.output_events import output_target

	channels = {}
	target = request_target(path, "GET" if method == "HEAD" else method, params)
	if target and target.kind == "DocType":
		regular_read = target.operation in {"read", "list"} and not params.get("run_method") and (
			command in _NATIVE_JSON or (not command and "/method/" not in path and not path.endswith(("/copy", "/copy/")))
		)
		channels[target.type] = (target.operation, target.channel, "native" if regular_read else "unknown")
		if target.type == "File" and target.name:
			for dt in attachment_doctypes({"name": target.name}):
				channels[dt] = ("read", target.channel, "unknown")
	if command in _FILE_DOWNLOADS or (not command and path.startswith("/private/files/")):
		url = params.get("file_url") if command else path
		if isinstance(url, str):
			for dt in attachment_doctypes({"file_url": url}):
				channels[dt] = ("download", "rest" if command else "website", "unknown")
	elif command == "frappe.core.api.file.zip_files":
		files = _json(params.get("files"))
		if isinstance(files, list):
			for dt in attachment_doctypes({"name": ["in", [item for item in files if isinstance(item, str)]]}):
				channels[dt] = ("download", "rest", "unknown")
	elif command in _PDFS:
		value = _json(params.get("doctype"))
		for dt in value if isinstance(value, dict) else [value]:
			if isinstance(dt, str):
				channels[dt] = ("download", "rest", "unknown")
	elif command in {BUILDER_EXPORT, DATA_EXPORT}:
		if output := output_target(path, params):
			channels[output[0]] = ("export", "desk", "unknown")
		if parent := selector(params.get("parent_doctype")):
			channels[parent] = ("export", "desk", "unknown")
	elif command == _IMPORT_TEMPLATE and params.get("export_records") != "blank_template":
		if dt := selector(params.get("doctype")):
			channels[dt] = ("export", "desk", "unknown")
	elif (not command and path == "/printview") or command == "frappe.www.printview.get_html_and_style":
		doc = _json(params.get("doc"))
		dt = doc.get("doctype") if isinstance(doc, dict) else (doc or params.get("doctype"))
		if isinstance(dt, str):
			channels[dt] = ("print", "rest" if command else "website", "unknown")
	elif not command and path.count("/") >= 2 and path.split("/")[1].casefold() in {dt.casefold() for dt in types}:
		channels[path.split("/")[1]] = ("print", "website", "unknown")
	elif command in {"upload_file", "frappe.handler.upload_file", "uploadfile", "frappe.handler.uploadfile", "frappe.utils.file_manager.upload"}:
		if dt := selector(params.get("doctype")):
			channels[dt] = ("write", "rest", "upload")
	elif command == "frappe.core.api.file.get_attached_images" or command == _WEBFORM + "get_form_data":
		if dt := selector(params.get("doctype")):
			channels[dt] = ("read", "rest", "unknown")
	elif command in _WEBFORM_OPERATIONS:
		field, operation = _WEBFORM_OPERATIONS[command]
		if name := selector(params.get(field)):
			dt = frappe.get_cached_value("Web Form", name, "doc_type")
			data = _json(params.get("data"))
			if operation == "write" and not (isinstance(data, dict) and data.get("name")):
				operation = "create"
			channels[dt] = (operation, "rest", "unknown")
	return channels


def match_request(path, method, params, rules):
	if not rules or method == "OPTIONS":
		return []
	command = route_command(path, params)
	if not command and path.startswith("/api/v2/method/"):
		parts = path.strip("/").split("/")
		if len(parts) == 5 and any(rule.rpc_method for rule in rules):
			from frappe.modules.utils import load_doctype_module

			try:
				command = load_doctype_module(parts[3]).__name__ + "." + parts[4]
			except (ImportError, frappe.DoesNotExistError):
				return []
	commands = {command}
	if command in {"upload_file", "frappe.handler.upload_file"} and (inner := selector(params.get("method"))):
		commands.add(inner)
	path = "/" + path.strip("/ ")
	if not command and not path.startswith(("/api/", "/private/")):
		path = path.removesuffix(".html")
	if _is_exempt_method(command) or (not command and path in _ALWAYS_PATHS):
		return []
	types = {r.source_doctype for r in rules if r.protect_native and r.source_doctype}
	channels = _native_channels(path, method, params, command, types) if types else {}
	if types and len(commands) > 1:
		inner_params = dict(params, cmd=inner)
		channels.update(_native_channels("/api/method/" + inner, method, inner_params, inner, types))
	channels = {dt.casefold(): value for dt, value in channels.items() if isinstance(dt, str)}
	result = []
	for rule in rules:
		if rule.protect_native and rule.source_doctype and (native := channels.get(rule.source_doctype.casefold())):
			result.append(Match(rule, *native))
		elif not command and any(
			path == route or path.startswith(route + "/") for route in rule.get("web_form_routes") or ()
		):
			result.append(Match(rule, "read", "website", "unknown"))
		elif command and rule.rpc_method and commands.intersection({rule.rpc_method, *(rule.get("rpc_aliases") or [])}):
			target = request_target(path, method, params)
			native = command in _NATIVE_JSON and target and target.type == rule.source_doctype
			result.append(Match(rule, rule.operation, "rest", "native" if native else "handler"))
		elif not command and rule.website_route:
			parts = rule.website_route.split("{name}")
			pattern = "([^/]+)".join(re.escape(part) for part in parts)
			if matched := re.fullmatch(pattern, path):
				name = matched[1] if matched.groups() else None
				result.append(Match(rule, rule.operation, "website", "handler", name))
	return result


def _matches(request):
	from dinext_common.infosec.privacy_settings import resources_enabled

	rules = frappe.cache.get_value(_REQUEST_INDEX, generator=lambda: resource_index() if resources_enabled() else [])
	return match_request(request.path, request.method, getattr(frappe.local, "form_dict", {}) or {}, rules)


def after_authentication():
	from dinext_common.infosec.export_context import BUILDER_EXPORT
	from dinext_common.infosec.privacy_consent import enforce_consent

	request = getattr(frappe.local, "request", None)
	if request:
		matches = frappe.local.privacy_matches = _matches(request)
		for match in matches:
			try:
				enforce_consent(match.resource.name)
			except frappe.PermissionError:
				frappe.local.privacy_consent_denied = True
				raise
			if match.operation == "export" and route_command(request.path, frappe.form_dict) == BUILDER_EXPORT:
				if str(frappe.form_dict.get("export_in_background") or 0) != "0":
					_guard_background_export(match.resource.source_doctype)
		for match in matches:
			if match.evidence_kind == "upload" and not cint(frappe.form_dict.get("is_private")):
				raise frappe.PermissionError(_("Attachments to this protected document type must be private."))
			if match.record_name:
				try:
					doc = frappe.get_doc(match.resource.source_doctype, match.record_name)
				except frappe.DoesNotExistError:
					raise frappe.PermissionError from None
				right = "write" if match.operation == "write" else "read"
				if not (doc.has_permission(right) or frappe.has_website_permission(doc, ptype=right)):
					raise frappe.PermissionError


def native_rows(body, params):
	# Column aliases and expressions could label a different field or fabricate a record key.
	for key in ("fields", "fieldname"):
		projection = _json(params.get(key))
		if projection:
			fields = projection if isinstance(projection, list) else [projection]
			if any(not isinstance(f, str) or (f != "*" and not _FIELD.fullmatch(f)) for f in fields):
				return []
	if not isinstance(body, dict):
		return []
	data = body.get("docs") or body.get("data") or body.get("message")
	if isinstance(data, dict) and isinstance(data.get("keys"), list) and isinstance(data.get("values"), list):
		keys = data["keys"]
		if not all(isinstance(k, str) for k in keys) or len(set(keys)) != len(keys):
			return []
		return [dict(zip(keys, row, strict=True)) for row in data["values"] if isinstance(row, list) and len(row) == len(keys)]
	if isinstance(data, dict):
		return [data]
	return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []


def row_evidence(rows, allowed, owners, actor):
	personal_rows = [row for row in rows if allowed.intersection(row.keys())]
	if not personal_rows:
		return {}
	names = {selector(row.get("name")) for row in personal_rows}
	subjects = {owners.get(name) for name in names}
	relation = "unknown"
	if None not in subjects:
		relation = "mixed" if len(subjects) > 1 else ("own" if actor in subjects else "foreign")
	return {"fields": tuple(sorted({f for row in personal_rows for f in allowed.intersection(row)})),
		"relation": relation, "disclosed": True}


def confirm_returned_rows(doctype, rows):
	"""Trusted handler callback for rows it actually projects into the outgoing response."""
	matches = getattr(frappe.local, "privacy_matches", None) or ()
	if not any(m.evidence_kind == "handler" and m.resource.source_doctype == doctype for m in matches):
		return
	projection = getattr(frappe.local, "privacy_rows", None)
	if projection is None:
		projection = frappe.local.privacy_rows = {}
	projection[doctype] = [
		{field: selector(value) if field == "name" else None for field, value in row.items()} for row in rows
	]


def website_context(context):
	"""Capture the stock My Account controller's verified current User for its template."""
	matches = getattr(frappe.local, "privacy_matches", None)
	if not matches or context.get("template") != "www/me.html" or context.get("path") != "me":
		return
	user = context.get("current_user")
	if getattr(user, "doctype", None) == "User" and user.name == frappe.session.user:
		frappe.local.privacy_profile = (user.name, user.full_name)


def _disclosure(match, request, response):
	from dinext_common.infosec.privacy_events import opaque_reference
	from dinext_common.infosec.privacy_sources import allowed_fieldnames, subjects_for_documents

	rows = []
	if match.evidence_kind == "native" and response.is_json:
		rows = native_rows(response.get_json(silent=True), frappe.form_dict)
	elif (projection := getattr(frappe.local, "privacy_rows", None)) and response.content_length != 0:
		rows = projection.get(match.resource.source_doctype, [])
	elif profile := getattr(frappe.local, "privacy_profile", None):
		if match.resource.source_doctype == "User" and response.mimetype == "text/html":
			from bs4 import BeautifulSoup

			node = BeautifulSoup(response.get_data(), "html.parser").select_one(".my-account-name")
			if node and profile[1] and node.get_text(strip=True) == profile[1].strip():
				rows = [{"name": profile[0], "full_name": True}]
	if not rows:
		return {}
	source = frappe.get_doc("Personal Data Source", match.resource.personal_data_source)
	rows = [row for row in rows if row.get("doctype", source.source_doctype) == source.source_doctype]
	allowed = set(allowed_fieldnames(source)) - {"name", "doctype"}
	relevant = [row for row in rows if allowed.intersection(row)]
	if not relevant:
		return {}
	names = {name for row in relevant if (name := selector(row.get("name")))}
	owners = subjects_for_documents(source, names) if names else {}
	evidence = row_evidence(relevant, allowed, owners, frappe.session.user)
	if len(relevant) == 1 and len(names) == 1:
		name = next(iter(names))
		evidence["target_id"] = opaque_reference(source.source_doctype, name, independent=True)
		if name in owners:
			evidence["owner_id"] = opaque_reference("User", owners[name], independent=True)
	return evidence


def emit_access(match, outcome, **kwargs):
	from dinext_common.infosec.privacy_events import record_access

	record_access(match.resource.name, outcome, operation=match.operation, channel=match.channel, **kwargs)


def _generic_denial(response, consent, website):
	suppress_response(response)
	response.status_code = 403
	from dinext_common.infosec.privacy_consent import consent_required_message

	route = privacy_settings.page_for(privacy_settings.CONSENT_PAGE) if consent else None
	message = consent_required_message(route) if consent else _("Not permitted")
	if consent and website:
		response.content_type = "text/html; charset=utf-8"
		response.set_data(f'<a href="{route}">{escape(message)}</a>')
	else:
		response.set_data(json.dumps({"message": message}, ensure_ascii=False))


def after_request(request, response=None):
	if response is None or getattr(frappe.local, "privacy_response_seen", False):
		return
	matches = getattr(frappe.local, "privacy_matches", None)
	if matches is None and response.status_code in {401, 403, 404}:
		matches = _matches(request)
	if not matches:
		return
	frappe.local.privacy_matches = matches
	frappe.local.privacy_response_seen = True
	response.headers["Cache-Control"] = "private, no-store"
	status = response.status_code
	outcome = "denied" if status in {401, 403, 404} else ("success" if 200 <= status < 400 else "failure")
	# Multiple classifiers may cover the same HTTP response. Require all consents and emit one observation.
	match = next((m for m in matches if m.evidence_kind == "native"), matches[0])
	try:
		evidence = {}
		if outcome == "denied":
			_generic_denial(response, getattr(frappe.local, "privacy_consent_denied", False), match.channel == "website")
		elif outcome == "failure":
			suppress_response(response)
			response.status_code = status
		elif request.method != "HEAD" and 200 <= status < 300 and status != 204:
			evidence = _disclosure(match, request, response)
		emit_access(match, outcome, response_status=response.status_code, **evidence)
	except Exception:
		suppress_response(response)
