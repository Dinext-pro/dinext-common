import re
from ipaddress import IPv6Address, ip_address

import frappe
from frappe import _


IDENTITY = re.compile(r"(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{64})")
TRACE_ID = re.compile(r"[0-9a-f]{32}")
GATEWAY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:~-]{0,127}")
ID_FILTERS = {
	"subject_id": IDENTITY,
	"target_id": IDENTITY,
	"trace_id": TRACE_ID,
	"gateway_request_id": GATEWAY_ID,
}
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
ROUTES = frozenset({
	"/", "/login", "/printview", "/app", "/app/{page}", "/private/files/{file}", "/{route}",
	"/api/{route}", "/api/method/{method}", "/api/v1/method/{method}", "/api/v2/method/{method}",
	"/api/resource/{doctype}", "/api/resource/{doctype}/{name}",
	"/api/v1/resource/{doctype}", "/api/v1/resource/{doctype}/{name}",
	"/api/v2/method/login", "/api/v2/method/logout", "/api/v2/method/ping", "/api/v2/method/upload_file",
	"/api/v2/method/run_doc_method", "/api/v2/method/{doctype}/{method}",
	"/api/v2/document/{doctype}", "/api/v2/document/{doctype}/{name}",
	"/api/v2/document/{doctype}/{name}/copy", "/api/v2/document/{doctype}/{name}/method/{method}",
	"/api/v2/doctype/{doctype}/meta", "/api/v2/doctype/{doctype}/count",
})
RESULT_CODES = frozenset({
	"success", "pending", "denied", "failure", "credentials_denied",
	"mfa_challenge", "password_reset_required", "permission_denied", "validation_failed",
})
AUTH_METHODS = frozenset({"password", "ldap", "delegated", "session_cookie", "api_key", "oauth2", "anonymous"})
SUBJECT_TYPES = frozenset({"user", "service", "system", "anonymous", "external_claim", "unknown"})
TARGET_KINDS = frozenset({"document", "doctype", "report", "page", "other"})
EXPORT_TYPES = frozenset({"query_report", "script_report", "custom_report", "report_builder", "data_export",
	"audit_journal", "security_metrics"})
EXPORT_FORMATS = frozenset({"CSV", "XLSX", "JSON"})


def address(value):
	if not isinstance(value, str) or len(value) > 45 or "%" in value:
		return None
	try:
		parsed = ip_address(value)
	except ValueError:
		return None
	return (parsed.ipv4_mapped or parsed) if isinstance(parsed, IPv6Address) else parsed


def matches(pattern, value):
	return isinstance(value, str) and len(value) <= 128 and pattern.fullmatch(value) is not None


def valid_correlation(field, value):
	return matches(ID_FILTERS[field], value) and (field != "trace_id" or value != "0" * 32)


def http_status(value):
	return type(value) is int and 100 <= value <= 599


def result_fields(outcome, status):
	result = {"result_code": outcome}
	if http_status(status):
		result["http_status"] = status
		if status >= 400:
			result["result_code"] = f"http_{status}"
	return result


def _valid_export(value):
	if not isinstance(value, dict) or not value or value.keys() - {
		"report_type", "format", "row_count", "selection_id",
	}:
		return False
	return all((
		"report_type" not in value or _one_of(value["report_type"], EXPORT_TYPES),
		"format" not in value or _one_of(value["format"], EXPORT_FORMATS),
		"row_count" not in value or (type(value["row_count"]) is int and 0 <= value["row_count"] < 2**63),
		"selection_id" not in value or matches(_DIGEST, value["selection_id"]),
	))


_DIGEST = re.compile(r"[0-9a-f]{64}")
_HTTP_ERROR_CODE = re.compile(r"http_[45][0-9]{2}")


def _one_of(value, allowed):
	return isinstance(value, str) and value in allowed


def _canonical_ip(value):
	parsed = address(value)
	return parsed is not None and str(parsed) == value


def _identity(value):
	return matches(IDENTITY, value)


_VALIDATORS = {
	"subject_type": lambda value: _one_of(value, SUBJECT_TYPES),
	"subject_id": _identity,
	"target_kind": lambda value: _one_of(value, TARGET_KINDS),
	"target_id": _identity,
	"initiator_id": _identity,
	"effective_user_id": _identity,
	"reporter_id": _identity,
	"data_owner_id": _identity,
	"auth_method": lambda value: _one_of(value, AUTH_METHODS),
	"http_method": lambda value: _one_of(value, HTTP_METHODS),
	"route": lambda value: _one_of(value, ROUTES),
	"http_status": http_status,
	"result_code": lambda value: _one_of(value, RESULT_CODES) or matches(_HTTP_ERROR_CODE, value),
	"peer_ip": _canonical_ip,
	"client_ip": _canonical_ip,
	"destination_ip": _canonical_ip,
	"trace_id": lambda value: valid_correlation("trace_id", value),
	"gateway_request_id": lambda value: valid_correlation("gateway_request_id", value),
	"export": _valid_export,
}


def validate_context(value):
	if (
		not isinstance(value, dict) or "result_code" not in value
		or value.keys() - _VALIDATORS.keys()
		or any(not _VALIDATORS[key](item) for key, item in value.items())
	):
		raise frappe.ValidationError(_("Invalid audit investigation context."))
	return value
