import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import frappe
from frappe import _

from dinext_common.infosec.context import validate_context

APPLICATION = "application"
ADMINISTRATIVE = "administrative"
STREAMS = (APPLICATION, ADMINISTRATIVE)
OUTCOMES = frozenset({"pending", "success", "denied", "failure"})
SOURCES = frozenset({"application", "desk", "rest", "auth", "directory", "system", "maintenance"})
SOURCE_ID = re.compile(r"[a-z][a-z0-9_-]{0,47}\Z")
CLIENT_KIND = re.compile(r"client\.[a-z][a-z0-9_-]{0,47}(?:\.[a-z][a-z0-9_-]{0,47})?\Z")
EVENT_ID = re.compile(r"[a-f0-9]{32}(?:[a-f0-9]{32})?\Z")
SCHEMA_VERSION = 2

# Resolution may fail during one attempt, so compare these fields only when both know them.
_RETRY_IDENTITY_FIELDS = (
	"subject_id", "initiator_id", "effective_user_id", "reporter_id", "target_kind", "target_id", "export",
	"data_owner_id",
)

ADMIN_DETAILS = frozenset({"operation", "changes", "mechanism", "initiator", "session_count"})
EVENTS = {
	"session.login": (APPLICATION, "login method factor phase"),
	"session.logout": (APPLICATION, "login started_at"),
	"session.second_factor": (APPLICATION, "login method factor phase"),
	"session.terminate": (ADMINISTRATIVE, "operation started_at mechanism initiator session_count"),
	"object.access": (APPLICATION, "operation channel document_created_at"),
	"privacy.access": (APPLICATION, "operation channel relation fields categories disclosed"),
	"privacy.export": (APPLICATION, "operation format count disclosed resources"),
	"privacy.consent": (ADMINISTRATIVE, "operation policy_version"),
	"object.delete": (ADMINISTRATIVE, "operation snapshot_id"),
	"output.generated": (APPLICATION, "operation operation_id format count"),
	"output.delivered": (APPLICATION, "operation operation_id format"),
	"output.printed": (APPLICATION, "operation operation_id device"),
	"output.written": (APPLICATION, "operation operation_id directory filename device"),
	"source.health": (APPLICATION, "operation phase"),
	"activity_log.warning": (APPLICATION, "operation phase"),
	"identity.user": (ADMINISTRATIVE, ADMIN_DETAILS),
	"identity.password": (ADMINISTRATIVE, ADMIN_DETAILS),
	"identity.role": (ADMINISTRATIVE, ADMIN_DETAILS),
	"identity.permissions": (ADMINISTRATIVE, ADMIN_DETAILS),
	"policy.change": (ADMINISTRATIVE, ADMIN_DETAILS),
	"journal.read": (ADMINISTRATIVE, "operation stream count"),
	"journal.export": (ADMINISTRATIVE, "operation stream count"),
	"journal.rotate": (ADMINISTRATIVE, "operation stream reason phase generation archive_adapter"),
	"journal.snapshot": (ADMINISTRATIVE, "operation snapshot_id"),
	"journal.status": (ADMINISTRATIVE, "operation"),
	"journal.rotation": (
		ADMINISTRATIVE, "stream previous_generation generation digest archive_receipt count sealed_at reason",
	),
	"integrity.check": (ADMINISTRATIVE, "operation components count phase"),
}
EXTERNAL_KINDS = frozenset({
	"output.printed", "output.written", "source.health", "activity_log.warning",
	"session.login", "session.logout", "session.second_factor",
	"identity.user", "identity.password", "identity.role", "identity.permissions", "session.terminate",
})
CLIENT_DETAIL_FIELDS = frozenset({
	"channel", "device", "directory", "filename", "format", "mechanism", "operation", "phase",
})

POLICY_FIELDS = frozenset({
	"enabled", "retention_days", "snapshot_retention_days", "generation_max_events", "archive_adapter",
	"collector_adapter", "integrity_adapter", "integrity_components", "integrity_interval_minutes", "scope",
	"archive_doctypes", "sources", "event_types", "enable_privacy_controls", "enable_subject_exports",
	"incompatible_roles",
})
_CHANGE_FIELDS = POLICY_FIELDS | frozenset("""
	name username email first_name middle_name last_name user_type role_profile_name module_profile
	roles login_after login_before simultaneous_sessions restrict_ip
	bypass_restrict_ip_check_if_2fa_enabled disabled desk_access two_factor_auth role_name
	role_profile role parent parenttype user allow for_value applicable_for apply_to_all_doctypes
	is_default hide_descendants permlevel if_owner select read write create delete submit cancel
	amend report export import share print page role_profiles block_modules session_expiry
	deny_multiple_sessions allow_consecutive_login_attempts allow_login_after_fail
	allow_login_using_mobile_number allow_login_using_user_name disable_user_pass_login
	dormant_days enable_two_factor_auth two_factor_method bypass_2fa_for_retricted_ip_users
	enable_password_policy minimum_password_score force_user_to_reset_password logout_on_password_reset
	login_with_email_link login_with_email_link_expiry password_reset_limit
	reset_password_link_expiry_duration rate_limit_email_link_login apply_strict_user_permissions
	disable_document_sharing
""".split())
_CONFIG_CHILD_FIELDS = frozenset("""
	target_kind application target_type target_name operation role document_type source_id principal
	allowed_kinds workstation_id event_kind detail_fields first_role second_role
""".split())
_NUMBER_FIELDS = frozenset({"count", "session_count"})
_TIME_FIELDS = frozenset({"started_at", "sealed_at"})
_PRIVACY_EVIDENCE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_-]{0,63}")
_PRIVACY_RELATIONS = frozenset({"own", "foreign", "mixed", "unknown"})


class AuditConflict(frappe.ValidationError):
	pass


class AuditUnavailable(frappe.ValidationError):
	http_status_code = 503


def utc_now():
	return datetime.now(timezone.utc)


def utc(value):
	try:
		if isinstance(value, str):
			value = datetime.fromisoformat(value.replace("Z", "+00:00"))
		if isinstance(value, datetime):
			return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
	except (ValueError, OverflowError):
		pass
	raise frappe.ValidationError(_("Invalid audit timestamp."))


def value_text(value, *, limit=140, required=False):
	if value is None or value == "":
		if not required:
			return None
	elif isinstance(value, str) and len(value) <= limit and value.isprintable():
		stripped = value.strip()
		if stripped:
			return stripped
		if not required:
			return None
	raise frappe.ValidationError(_("Invalid audit text value."))


def packed(value):
	return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def digest(value):
	return hashlib.sha256(packed(value).encode()).hexdigest()


def event_definition(kind, *, replay=False):
	if isinstance(kind, str) and kind in EVENTS:
		stream, fields = EVENTS[kind]
		return stream, frozenset(fields.split()) if isinstance(fields, str) else fields
	if isinstance(kind, str) and CLIENT_KIND.fullmatch(kind):
		if replay:
			return APPLICATION, CLIENT_DETAIL_FIELDS
		from dinext_common.infosec.settings import client_detail_fields

		fields = client_detail_fields(kind)
		if fields is not None:
			return APPLICATION, fields
	raise frappe.ValidationError(_("Unknown audit event kind."))


def _safe_scalar(value):
	if value is None or isinstance(value, bool):
		return value
	if isinstance(value, int) and -(2**31) <= value < 2**31:
		return value
	return value_text(value, limit=512)


def _change_value(value):
	if isinstance(value, (tuple, list)):
		if len(value) > 64:
			raise frappe.ValidationError(_("Too many audit change values."))
		result = []
		for item in value:
			if isinstance(item, dict):
				if not item.keys() <= _CONFIG_CHILD_FIELDS:
					raise frappe.ValidationError(_("Unexpected audit change field."))
				result.append({name: _safe_scalar(content) for name, content in item.items()})
			else:
				result.append(_safe_scalar(item))
		return result
	return _safe_scalar(value)


def _changes(value):
	if not isinstance(value, (list, tuple)) or len(value) > 64:
		raise frappe.ValidationError(_("Invalid audit changes."))
	result = []
	for row in value:
		if (
			not isinstance(row, dict)
			or row.keys() != {"field", "before", "after"}
			or not isinstance(row["field"], str)
			or row["field"] not in _CHANGE_FIELDS
		):
			raise frappe.ValidationError(_("Unexpected audit change field."))
		result.append({
			"field": row["field"],
			"before": _change_value(row["before"]),
			"after": _change_value(row["after"]),
		})
	return result


def _detail(key, value):
	if key == "resources":
		if not isinstance(value, (tuple, list)) or len(value) > 256 or any(
			not isinstance(item, str) or not SOURCE_ID.fullmatch(item) for item in value
		):
			raise frappe.ValidationError(_("Invalid personal data audit evidence."))
		return sorted(set(value))
	if key in {"fields", "categories"}:
		if not isinstance(value, (tuple, list)) or len(value) > 64 or any(
			not isinstance(item, str) or not _PRIVACY_EVIDENCE.fullmatch(item) for item in value
		):
			raise frappe.ValidationError(_("Invalid personal data audit evidence."))
		return sorted(set(value))
	if key == "disclosed":
		if type(value) is not bool:
			raise frappe.ValidationError(_("Invalid personal data audit evidence."))
		return value
	if key == "relation":
		if not isinstance(value, str) or value not in _PRIVACY_RELATIONS:
			raise frappe.ValidationError(_("Invalid personal data audit evidence."))
		return value
	if key == "changes":
		return _changes(value)
	if key in _TIME_FIELDS:
		return utc(value).isoformat()
	if key in _NUMBER_FIELDS:
		if type(value) is not int or not 0 <= value < 2**31:
			raise frappe.ValidationError(_("Invalid audit count."))
		return value
	if key == "components":
		if not isinstance(value, (tuple, list)) or len(value) > 64:
			raise frappe.ValidationError(_("Invalid integrity components."))
		return [value_text(component, limit=64, required=True) for component in value]
	limit = 256 if key in {"directory", "reason"} else 140
	return value_text(value, limit=limit)


def clean_details(details, allowed):
	if not isinstance(details, dict) or not details.keys() <= allowed:
		raise frappe.ValidationError(_("Unexpected audit event detail."))
	safe = {key: _detail(key, value) for key, value in details.items() if value is not None}
	safe = {key: value for key, value in safe.items() if value is not None}
	if len(packed(safe)) > 24_000:
		raise frappe.ValidationError(_("Audit event details are too large."))
	return safe


@dataclass(frozen=True)
class AuditEvent:
	event_id: str
	occurred_at: datetime
	received_at: datetime
	actor: str
	kind: str
	outcome: str
	stream: str
	source: str
	details: dict
	schema_version: int
	context: dict
	target_type: str | None = None
	target_name: str | None = None
	external_id: str | None = None
	session_id: str | None = None
	request_id: str | None = None
	workstation_id: str | None = None
	site: str | None = None
	instance_id: str | None = None
	node: str | None = None
	app_version: str | None = None
	occurrence_supplied: bool = False

	def envelope(self):
		return {
			"event_id": self.event_id, "occurred_at": self.occurred_at.isoformat(), "actor": self.actor,
			"kind": self.kind, "outcome": self.outcome, "stream": self.stream, "source": self.source,
			"received_at": self.received_at.isoformat(), "site": self.site, "instance_id": self.instance_id,
			"node": self.node, "app_version": self.app_version, "details": self.details,
			"target_type": self.target_type, "target_name": self.target_name,
			"external_id": self.external_id, "session_id": self.session_id, "request_id": self.request_id,
			"workstation_id": self.workstation_id, "occurrence_supplied": self.occurrence_supplied,
			"schema_version": self.schema_version, "context": self.context,
		}

	@property
	def retry_identity(self):
		return {field: digest(self.context[field]) for field in _RETRY_IDENTITY_FIELDS if field in self.context}

	@property
	def fingerprint(self):
		envelope = self.envelope()
		if self.external_id:
			del envelope["context"]
			for field in ("request_id", "received_at", "node", "app_version"):
				del envelope[field]
			if not self.occurrence_supplied:
				del envelope["occurred_at"]
		return digest(envelope)


def retry_evidence(event, fingerprint, known):
	current = event.retry_identity if event.external_id else {}
	if fingerprint != event.fingerprint or any(known[field] != current[field] for field in known.keys() & current.keys()):
		raise AuditConflict(_("Conflicting audit event identifier."))
	return known | current


def validate_event_context(schema_version, context):
	if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
		raise frappe.ValidationError(_("Invalid audit event."))
	return validate_context(context)


def validate(event, *, replay=False):
	if (
		not isinstance(event, AuditEvent) or not isinstance(event.event_id, str) or not EVENT_ID.fullmatch(event.event_id)
		or not isinstance(event.outcome, str) or event.outcome not in OUTCOMES or event.stream not in STREAMS
		or type(event.occurrence_supplied) is not bool
	):
		raise frappe.ValidationError(_("Invalid audit event."))
	if not isinstance(event.source, str) or (event.source not in SOURCES and not (
		event.source.startswith("external.") and SOURCE_ID.fullmatch(event.source[9:])
	)):
		raise frappe.ValidationError(_("Invalid audit event source."))
	stream, allowed = event_definition(event.kind, replay=replay)
	if event.stream != stream and not (event.kind == "journal.rotation" and event.source == "maintenance"):
		raise frappe.ValidationError(_("Invalid audit stream."))
	if event.external_id and event.event_id != digest([event.source, event.external_id]):
		raise frappe.ValidationError(_("Invalid audit identifier."))
	if event.details != clean_details(event.details, allowed):
		raise frappe.ValidationError(_("Invalid audit event details."))
	validate_event_context(event.schema_version, event.context)
	for field in ("actor", "target_type", "target_name", "external_id", "session_id", "request_id", "workstation_id",
		"site", "instance_id", "node", "app_version",
	):
		content = getattr(event, field)
		if content != value_text(content, required=field == "actor"):
			raise frappe.ValidationError(_("Invalid audit event."))
	utc(event.occurred_at)
	utc(event.received_at)
	return event
