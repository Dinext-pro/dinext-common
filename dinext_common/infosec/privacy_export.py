"""Subject-bound native requests and controlled delivery of private JSON exports."""

import base64
import hashlib
import hmac
import io
import json
import re
from html import escape
from urllib.parse import urlencode
from uuid import uuid4

import frappe
from frappe import _
from cryptography.fernet import Fernet, InvalidToken
from werkzeug.wrappers import Response
from frappe.core.doctype.file.file import File
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils.password import get_encryption_key
from frappe.website.doctype.personal_data_download_request.personal_data_download_request import PersonalDataDownloadRequest

from dinext_common.infosec import privacy_settings
from dinext_common.infosec import privacy_sources as sources

REQUEST = "Personal Data Download Request"
STATUS = "custom_privacy_export_status"
POLICY = "custom_privacy_export_policy"
FILE_ID = "custom_privacy_export_file"
_REQUEST_ID = re.compile(r"pdx-[0-9a-f]{32}\Z")
_FILE_PREFIX = "subject-export-pdx-"
_NATIVE_EXPORT_URL_PREFIX = "/private/files/Personal-Data-"
_INTERNAL = object()
MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 25000


def enabled():
	return privacy_settings.subject_exports_enabled()


def install_request_fields():
	create_custom_fields({REQUEST: [
		{"fieldname": STATUS, "label": "Personal Data Export Status", "fieldtype": "Select",
		 "options": "\nQueued\nReady\nFailed", "insert_after": "user_name", "read_only": 1, "no_copy": 1},
		{"fieldname": POLICY, "label": "Personal Data Export Policy Digest", "fieldtype": "Data",
		 "insert_after": STATUS, "read_only": 1, "hidden": 1, "no_copy": 1},
		{"fieldname": FILE_ID, "label": "Personal Data Export File", "fieldtype": "Data",
		 "insert_after": POLICY, "read_only": 1, "hidden": 1, "no_copy": 1},
	]})


def session_subject(requested=None):
	user = frappe.session.user
	if (not user or user in ("Guest", "System") or (frappe.session.get("data") or {}).get("impersonated_by")
		or getattr(frappe.local, "infosec_impersonator", None)):
		raise frappe.PermissionError
	if requested and requested != user:
		raise frappe.PermissionError
	return user


def managed_name(name):
	return isinstance(name, str) and bool(_REQUEST_ID.fullmatch(name))


def _reject_managed_web_form():
	if not frappe.flags.in_web_form:
		return
	user = frappe.session.user
	if not user or user == "Guest":
		route = "/login?" + urlencode({"redirect-to": privacy_settings.DOWNLOAD_PAGE})
		label = _("Log in")
	else:
		route = privacy_settings.page_for(privacy_settings.DOWNLOAD_PAGE, user)
		label = _("My Personal Data") if route == privacy_settings.DESK_PAGE else _("Personal Data Downloads")
	link = f'<a href="{escape(route)}">{escape(label)}</a>'
	frappe.throw(_("Managed personal data downloads are available at {0}.").format(link), frappe.PermissionError)


class SubjectDataRequest(PersonalDataDownloadRequest):
	def insert(self, *args, **kwargs):
		if not enabled():
			if managed_name(self.name) or managed_name(kwargs.get("set_name")):
				raise frappe.PermissionError
			return super().insert(*args, **kwargs)
		_reject_managed_web_form()
		self.flags.name_set = False
		self.user = session_subject(self.user)
		self.owner = self.user
		self.amended_from = None
		self.set(STATUS, "Queued")
		self.set(POLICY, None)
		self.set(FILE_ID, None)
		kwargs["set_name"] = "pdx-" + uuid4().hex
		self.flags.privacy_export_insert = _INTERNAL
		try:
			return super().insert(*args, **kwargs)
		finally:
			self.flags.pop("privacy_export_insert", None)

	def has_permission(self, permtype="read", *, debug=False, user=None):
		if permtype == "create" and self.flags.privacy_export_insert is _INTERNAL:
			return (user or frappe.session.user) == self.user == session_subject()
		if managed_name(self.name) and permtype in {"read", "select", "print", "email", "export", "share", "write"}:
			try:
				subject = session_subject(self.user)
			except frappe.PermissionError:
				return False
			if self.owner != subject or (user and user != subject):
				return False
		return super().has_permission(permtype, debug=debug, user=user)

	def validate(self):
		if enabled():
			_reject_managed_web_form()
		if managed_name(self.name):
			session_subject(self.user)
			if self.owner != self.user or not self.is_new():
				raise frappe.PermissionError

	def before_rename(self, old, new, merge=False):
		if managed_name(self.name) or managed_name(old) or managed_name(new):
			raise frappe.PermissionError

	def after_insert(self):
		if not managed_name(self.name):
			if enabled():
				raise frappe.PermissionError
			return super().after_insert()
		from dinext_common.infosec.privacy_events import record_export
		record_export("request")
		frappe.enqueue(
			"dinext_common.infosec.privacy_export.generate", request_name=self.name,
			queue="long", job_id=self.name, enqueue_after_commit=True,
		)

	def generate_file_and_send_mail(self, personal_data=None):
		if managed_name(self.name):
			return generate(self.name)
		if enabled():
			raise frappe.PermissionError
		return super().generate_file_and_send_mail(personal_data)


def _require_enabled():
	if not enabled():
		raise frappe.PermissionError


@frappe.whitelist(methods=["POST"])
def request_export():
	_require_enabled()
	user = session_subject()
	# This operation creates an owned request without a general Create grant on the native DocType.
	doc = frappe.get_doc({"doctype": REQUEST, "user": user}).insert()
	return doc.name


def _request(request_name, lock=False):
	_require_enabled()
	user = session_subject()
	if not managed_name(request_name):
		raise frappe.PermissionError
	req = frappe.db.get_value(REQUEST, request_name, ["name", "user", "owner", STATUS, POLICY, FILE_ID],
		as_dict=True, for_update=lock)
	if not req or req.user != user or req.owner != user or not frappe.db.get_value("User", user, "enabled"):
		raise frappe.PermissionError
	return req


def is_export_attachment(doc):
	is_request_attachment = doc.get("attached_to_doctype") == REQUEST
	url = doc.get("file_url") or ""
	if (
		(is_request_attachment and managed_name(doc.get("attached_to_name")))
		or (doc.get("file_name") or "").startswith(_FILE_PREFIX)
		or url.startswith("/private/files/" + _FILE_PREFIX)
	):
		return True
	return (is_request_attachment or url.startswith(_NATIVE_EXPORT_URL_PREFIX)) and enabled()


def file_query_conditions(user=None, doctype=None):
	"""Exclude reserved native File rows from permission-aware lists and get_value."""
	if enabled():
		return (
			"COALESCE(`tabFile`.`file_name`, '') NOT LIKE 'subject-export-pdx-%'"
			" AND COALESCE(`tabFile`.`file_url`, '') NOT LIKE '/private/files/subject-export-pdx-%'"
			" AND COALESCE(`tabFile`.`file_url`, '') NOT LIKE '/private/files/Personal-Data-%'"
			" AND COALESCE(`tabFile`.`attached_to_doctype`, '') != 'Personal Data Download Request'"
		)
	return (
		"COALESCE(`tabFile`.`file_name`, '') NOT LIKE 'subject-export-pdx-%'"
		" AND COALESCE(`tabFile`.`file_url`, '') NOT LIKE '/private/files/subject-export-pdx-%'"
		" AND NOT (COALESCE(`tabFile`.`attached_to_doctype`, '') = 'Personal Data Download Request'"
		" AND COALESCE(`tabFile`.`attached_to_name`, '') LIKE 'pdx-%')"
	)


class SubjectExportFileMixin:
	"""Close standard File operations even when the site's export option is turned off."""

	def has_permission(self, permtype="read", *, debug=False, user=None):
		if is_export_attachment(self) and self.flags.privacy_export_write is not _INTERNAL:
			return False
		return super().has_permission(permtype, debug=debug, user=user)

	def get_content(self):
		if is_export_attachment(self) and self.flags.privacy_export_write is not _INTERNAL:
			raise frappe.PermissionError
		return super().get_content()

	def is_downloadable(self):
		return not is_export_attachment(self) and super().is_downloadable()

	def validate(self):
		if self.flags.privacy_export_write is not _INTERNAL and (
			is_export_attachment(self) or (self.get_doc_before_save() and is_export_attachment(self.get_doc_before_save()))
		):
			raise frappe.PermissionError
		return super().validate()


def _json(value):
	return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":")).encode("utf-8")


def _file_cipher(request_name, policy_digest):
	binding = f"subject-export/file/v1/{request_name}/{policy_digest}".encode()
	key = hmac.digest(get_encryption_key().encode(), binding, "sha256")
	return Fernet(base64.urlsafe_b64encode(key))


def _projection(user, *, build_file):
	output = io.BytesIO() if build_file else None
	signature = hmac.new(get_encryption_key().encode(), b"subject-export/policy/v1\n", hashlib.sha256)
	count = 0
	contributing_sources = []

	def write(chunk):
		if output.tell() + len(chunk) > MAX_BYTES:
			raise frappe.ValidationError(_("The personal data export exceeds the configured size limit."))
		output.write(chunk)

	if build_file:
		write(b"{")
	for index, source in enumerate(sources.sources_for_doctype()):
		meta = sources.validate_source(source)
		signature.update(_json(["source", sources.policy_description(source, meta)]) + b"\n")
		if build_file:
			if index:
				write(b",")
			write(_json(source.source_title) + b":[")
		rows = sources.authorized_rows(source, meta, user, include_values=build_file)
		for row_index, (row, fields) in enumerate(rows):
			if row_index == 0:
				contributing_sources.append(source.name)
			count += 1
			if count > MAX_ROWS:
				raise frappe.ValidationError(_("The personal data export exceeds the configured size limit."))
			signature.update(_json(["row", row.name, row.creation, row.modified, fields]) + b"\n")
			if build_file:
				if row_index:
					write(b",")
				write(_json({name: row.get(name) for name in fields}))
		if build_file:
			write(b"]")
	if build_file:
		write(b"}")
	return output.getvalue() if build_file else None, signature.hexdigest(), count, tuple(contributing_sources)


def generate(request_name):
	"""Idempotent queue entry point. The queue carries only the request identifier."""
	from dinext_common.infosec.privacy_events import record_export

	req = _request(request_name, lock=True)
	if req.get(STATUS) == "Ready":
		return
	attachment = None
	stage = "source validation and projection"
	savepoint = "privacy_export_" + uuid4().hex
	frappe.db.savepoint(savepoint)
	try:
		body, policy, count, _source_ids = _projection(req.user, build_file=True)
		# Raw File helpers can only obtain ciphertext, including on upstream Frappe installations.
		stage = "private File creation"
		attachment = frappe.get_doc({
			"doctype": "File", "is_private": 1, "attached_to_doctype": REQUEST,
			"attached_to_name": req.name, "file_name": f"subject-export-{req.name}.bin",
			"content": _file_cipher(req.name, policy).encrypt(body),
		})
		del body
		attachment.flags.privacy_export_write = _INTERNAL
		attachment.insert(ignore_permissions=True)
		frappe.db.set_value(REQUEST, req.name, {FILE_ID: attachment.name, POLICY: policy, STATUS: "Ready"})
		stage = "audit recording"
		record_export("generate", count=count)
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
		raise frappe.RetryBackgroundJobError from None
	except Exception as error:
		frappe.logger("privacy_export").warning("Personal data export failed during %s (%s)", stage, type(error).__name__)
		# Savepoint rollbacks do not run Frappe's filesystem callbacks.
		frappe.db.rollback(save_point=savepoint)
		if attachment and attachment.flags.new_file:
			attachment.on_rollback()
		frappe.db.set_value(REQUEST, req.name, STATUS, "Failed")
	finally:
		if attachment:
			attachment.flags.pop("privacy_export_write", None)


@frappe.whitelist(methods=["GET"])
def download(request_name: str):
	req = _request(request_name)
	if req.get(STATUS) != "Ready" or not req.get(FILE_ID):
		raise frappe.PermissionError
	file = frappe.get_doc("File", req[FILE_ID])
	if not file.is_private or file.attached_to_doctype != REQUEST or file.attached_to_name != req.name:
		raise frappe.PermissionError

	_body, policy, count, source_ids = _projection(req.user, build_file=False)
	if not hmac.compare_digest(req[POLICY] or "", policy):
		raise frappe.PermissionError(_("Request a new personal data export."))
	# Use the unbound native reader only here, after verifying the authoritative File binding.
	try:
		ciphertext = File.get_content(file)
		body = _file_cipher(req.name, policy).decrypt(ciphertext.encode("ascii") if isinstance(ciphertext, str) else ciphertext)
	except InvalidToken:
		raise frappe.PermissionError(_("Request a new personal data export.")) from None
	response = Response(mimetype="application/json", headers={
		"Content-Disposition": 'attachment; filename="personal-data.json"',
		"Cache-Control": "private, no-store",
		"X-Content-Type-Options": "nosniff",
	})
	frappe.local.privacy_download_response = (response, count, body, source_ids)
	return response


def audit_download_response(request, response=None):
	from dinext_common.infosec.privacy_events import record_export

	pending = getattr(frappe.local, "privacy_download_response", None)
	if pending is None:
		return
	frappe.local.privacy_download_response = None
	prepared, count, body, source_ids = pending
	if response is not prepared or response.status_code != 200 or request.method != "GET":
		return
	try:
		record_export("download", disclosed=True, count=count, sources=source_ids)
	except Exception:
		# Frappe logs exceptions in after_request but continues sending the response.
		# The body is attached only after the required event has been accepted.
		response.set_data(b"")
		response.status_code = 503
		response.headers.pop("Content-Disposition", None)
		raise
	response.set_data(body)


def recent_requests():
	_require_enabled()
	user = session_subject()
	return frappe.get_all(REQUEST, filters={
		"name": ["like", "pdx-%"], "owner": user, "user": user,
	}, fields=["name", "creation", STATUS + " as status"], order_by="creation desc", limit_page_length=25)
