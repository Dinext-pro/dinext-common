
import frappe
from frappe import _
from frappe.utils import cint

from dinext_common.infosec.events import (
	CLIENT_DETAIL_FIELDS,
	CLIENT_KIND,
	EXTERNAL_KINDS,
	POLICY_FIELDS,
	SOURCE_ID,
	value_text,
)

SETTINGS = "Information Security Settings"
BASE_ROLE = "Information Security User"
APP_READER = "Information Security Audit Reader"
ADMIN_READER = "Information Security Admin Audit Reader"
POLICY_ROLE = "Information Security Policy Manager"
ARCHIVE_ROLE = "Information Security Archive Operator"
EXPORT_ROLE = "Information Security Audit Exporter"
SNAPSHOT_ROLE = "Information Security Snapshot Reader"
ACTION_ROLES = {
	"application": APP_READER, "administrative": ADMIN_READER, "policy": POLICY_ROLE,
	"rotation": ARCHIVE_ROLE, "export": EXPORT_ROLE, "snapshot": SNAPSHOT_ROLE,
}
ROLES = (BASE_ROLE, *ACTION_ROLES.values())
SCOPE_OPERATIONS = frozenset({
	"read", "list", "write", "create", "delete", "execute", "print", "export", "download", "page", "report",
})
ADAPTER_FIELDS = {"archive": "archive_adapter", "collector": "collector_adapter", "integrity": "integrity_adapter"}
INTEGRITY_HOOK = "information_security_integrity_components"
EVENT_TYPES_HOOK = "information_security_event_types"
DEFAULT_RETENTION_DAYS = 180
DEFAULT_GENERATION_MAX_EVENTS = 5000
DEFAULT_INTEGRITY_INTERVAL = 60
_CHILD_FIELDS = {
	"scope": ("target_kind", "application", "target_type", "target_name", "operation", "role"),
	"archive_doctypes": ("document_type",),
	"sources": ("source_id", "principal", "allowed_kinds", "workstation_id"),
	"event_types": ("event_kind", "detail_fields"),
}


def current_user():
	return getattr(getattr(frappe.local, "session", None), "user", None) or "System"


def get_settings():
	return frappe.get_doc(SETTINGS)


def is_enabled():
	try:
		return bool(frappe.db.get_single_value(SETTINGS, "enabled"))
	except frappe.DoesNotExistError:
		if frappe.db.exists("DocType", SETTINGS):
			raise
		frappe.clear_last_message()
		return False


def ensure_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True, ignore_if_duplicate=True
			)


def _roles(user):
	user = user or current_user()
	if user in {"Guest", "System"} or not frappe.db.get_value("User", user, "enabled"):
		return set()
	return set(frappe.get_all("Has Role", filters={
		"parent": user, "parenttype": "User", "parentfield": "roles",
	}, pluck="role"))


def current_roles(user=None):
	return _roles(user)


def can(action, user=None):
	if action == "workspace":
		return not _roles(user).isdisjoint(ROLES)
	return action in ACTION_ROLES and ACTION_ROLES[action] in _roles(user)


def _target_application(target_kind, target_type):
	module = frappe.get_cached_value(target_kind, target_type, "module")
	return frappe.get_cached_value("Module Def", module, "app_name") if module else None


def matches_scope(target_kind, target_type, target_name, operation, *, user=None):
	if target_kind not in {"DocType", "Page", "Report"} or operation not in SCOPE_OPERATIONS:
		return False
	policy = get_settings()
	if not cint(policy.enabled):
		return False
	roles = None
	for rule in policy.scope:
		if (
			rule.target_kind != target_kind or (rule.target_type and rule.target_type != target_type)
			or (rule.target_name and rule.target_name != target_name)
			or (rule.operation and rule.operation != operation)
		):
			continue
		application = getattr(rule, "application", None)
		if application and _target_application(target_kind, target_type) != application:
			continue
		if not rule.role:
			return True
		if roles is None:
			roles = current_roles(user)
		if rule.role in roles:
			return True
	return False


def protected_doctypes():
	policy = get_settings()
	if not cint(policy.enabled):
		return []
	rules = [rule for rule in policy.scope if rule.target_kind == "DocType"]
	doctypes = {rule.target_type for rule in rules if rule.target_type}
	applications = {rule.application for rule in rules if not rule.target_type}
	if applications:
		modules = frappe.get_all("Module Def", filters={"app_name": ["in", sorted(applications)]}, pluck="name")
		if modules:
			doctypes.update(frappe.get_all("DocType", filters={"module": ["in", modules]}, pluck="name"))
	return sorted(doctypes)


def archives(doctype):
	policy = get_settings()
	return bool(cint(policy.enabled) and any(row.document_type == doctype for row in policy.archive_doctypes))


def split_values(value):
	return [item.strip() for item in (value or "").splitlines() if item.strip()]


def _declared_event_types():
	declared = frappe.get_hooks(EVENT_TYPES_HOOK, default={})
	if not isinstance(declared, dict):
		return {}
	result = {}
	for kind, schema in declared.items():
		if (
			CLIENT_KIND.fullmatch(kind) and isinstance(schema, dict) and schema.get("version") == [1]
			and isinstance(schema.get("details", []), list)
			and frozenset(schema.get("details", [])) <= CLIENT_DETAIL_FIELDS
		):
			result[kind] = frozenset(schema.get("details", []))
	return result


def client_detail_fields(kind):
	declared = _declared_event_types()
	for row in get_settings().event_types:
		if row.event_kind == kind:
			return frozenset(split_values(row.detail_fields))
	return declared.get(kind)


def get_external_source(source_id, *, user=None):
	if not isinstance(source_id, str) or not SOURCE_ID.fullmatch(source_id):
		return None
	policy = get_settings()
	if cint(policy.enabled):
		for row in policy.sources:
			if row.source_id == source_id and row.principal == (user or current_user()):
				return row
	return None


def _mapping(hook, kind):
	mapping = frappe.get_hooks(hook, default={})
	if isinstance(mapping, dict):
		children = mapping.get(kind, {})
		return children if isinstance(children, dict) else {}
	return {}


def _configured(hook, kind, identifier):
	if not identifier:
		return None
	paths = _mapping(hook, kind).get(identifier)
	# Multiple apps defining the same identifier would make its trust boundary ambiguous.
	if not isinstance(paths, (list, tuple)) or len(paths) != 1 or not isinstance(paths[0], str):
		raise frappe.ValidationError(_("The audit adapter is unavailable or ambiguous."))
	return paths[0]


def adapter(kind, identifier):
	path = _configured("information_security_adapters", kind, identifier)
	return frappe.get_attr(path) if path else None


def approved_components(identifier):
	registered = frozenset(_mapping(INTEGRITY_HOOK, identifier))
	if identifier == "configured_files":
		paths = frappe.conf.get("information_security_integrity_files")
		if isinstance(paths, dict):
			registered |= {key for key in paths if isinstance(key, str) and SOURCE_ID.fullmatch(key)}
	return registered


def _validate_scope(doc):
	keys = set()
	for rule in doc.scope:
		if rule.target_kind not in {"DocType", "Page", "Report"}:
			raise frappe.ValidationError(_("Invalid audit scope target kind."))
		rule.target_type = value_text(rule.target_type)
		rule.target_name = value_text(rule.target_name)
		rule.application = value_text(rule.application)
		if not rule.target_type and not rule.application:
			raise frappe.ValidationError(_("Select an application or an audit scope target."))
		if rule.application and rule.application not in frappe.get_installed_apps():
			raise frappe.ValidationError(_("The audit scope application is not installed."))
		if rule.operation and rule.operation not in SCOPE_OPERATIONS:
			raise frappe.ValidationError(_("Invalid audit scope operation."))
		if rule.target_type and not frappe.db.exists(rule.target_kind, rule.target_type):
			raise frappe.ValidationError(_("Audit scope target does not exist."))
		if (
			rule.application and rule.target_type
			and _target_application(rule.target_kind, rule.target_type) != rule.application
		):
			raise frappe.ValidationError(_("The audit scope target belongs to another application."))
		key = (rule.target_kind, rule.application, rule.target_type, rule.target_name,
			rule.operation or None, rule.role or None)
		if key in keys:
			raise frappe.ValidationError(_("Duplicate audit scope rule."))
		keys.add(key)


def _tokens(value, permitted):
	values = set(split_values(value))
	if not values <= permitted or len(values) > 32:
		raise frappe.ValidationError(_("Invalid audit configuration values."))
	return "\n".join(sorted(values))


def _validate_sources(doc):
	declared = _declared_event_types()
	kinds = set()
	for row in doc.event_types:
		if (
			not isinstance(row.event_kind, str) or not CLIENT_KIND.fullmatch(row.event_kind) or row.event_kind in kinds
		):
			raise frappe.ValidationError(_("Invalid or duplicate client audit event kind."))
		kinds.add(row.event_kind)
		row.detail_fields = _tokens(row.detail_fields, declared.get(row.event_kind, CLIENT_DETAIL_FIELDS))
	sources = set()
	for row in doc.sources:
		if (
			not isinstance(row.source_id, str) or not SOURCE_ID.fullmatch(row.source_id)
			or row.source_id in sources
			or row.principal in {"Guest", "Administrator"} or not row.principal
		):
			raise frappe.ValidationError(_("Invalid or duplicate audit source."))
		row.allowed_kinds = _tokens(row.allowed_kinds, kinds | declared.keys() | EXTERNAL_KINDS)
		if not row.allowed_kinds:
			raise frappe.ValidationError(_("An audit source needs at least one event kind."))
		row.workstation_id = value_text(row.workstation_id)
		sources.add(row.source_id)


def policy_values(doc):
	if not doc:
		return {}
	values = {}
	for name in sorted(POLICY_FIELDS - _CHILD_FIELDS.keys()):
		value = doc.get(name)
		values[name] = ", ".join(split_values(value)) if name == "integrity_components" else value
	for name, fields in _CHILD_FIELDS.items():
		rows = [
			{field: ", ".join(split_values(row.get(field))) if field in {"allowed_kinds", "detail_fields"}
				else row.get(field) for field in fields}
			for row in (doc.get(name) or [])
		]
		values[name] = sorted(rows, key=lambda row: tuple(row[field] or "" for field in fields))
	return values


def validate_settings(doc):
	from dinext_common.infosec.deletion import is_supported_archive_type
	from dinext_common.infosec.management import authorize

	authorize("policy", target_type=SETTINGS)
	for field in _CHILD_FIELDS:
		if len(doc.get(field) or []) > 64:
			raise frappe.ValidationError(_("Too many audit configuration rows."))
	if not 1 <= cint(doc.retention_days) <= 36500:
		raise frappe.ValidationError(_("Audit retention must be between 1 and 36500 days."))
	if not 2 <= cint(doc.generation_max_events) <= 50000:
		raise frappe.ValidationError(_("An audit generation must allow between 2 and 50000 events."))
	if not 5 <= cint(doc.integrity_interval_minutes) <= 10080:
		raise frappe.ValidationError(_("Integrity checks must be 5 to 10080 minutes apart."))
	for kind, field in ADAPTER_FIELDS.items():
		_configured("information_security_adapters", kind, doc.get(field))
	if doc.integrity_adapter:
		doc.integrity_components = _tokens(
			doc.integrity_components, approved_components(doc.integrity_adapter)
		)
		if not doc.integrity_components:
			raise frappe.ValidationError(_("Select at least one registered integrity component."))
	elif doc.integrity_components:
		raise frappe.ValidationError(_("Select a registered integrity verifier."))
	_validate_scope(doc)
	_validate_sources(doc)
	for row in doc.archive_doctypes:
		if not is_supported_archive_type(row.document_type, frappe.get_meta(row.document_type)):
			raise frappe.ValidationError(_("This document type cannot be preserved in the audit archive."))


def record_settings_change(doc):
	from dinext_common.infosec.journal import STATE
	from dinext_common.infosec.recorder import make_event, record_change

	before = policy_values(doc.get_doc_before_save())
	after = policy_values(doc)
	changes = [
		{"field": name, "before": before.get(name), "after": value}
		for name, value in after.items() if before.get(name) != value
	]
	integrity_fields = {"integrity_adapter", "integrity_components", "integrity_interval_minutes"}
	if integrity_fields.intersection(change["field"] for change in changes):
		frappe.db.set_value(STATE, "integrity", {"status": None, "checked_at": None}, update_modified=False)
	if changes:
		record_change(make_event(
			"policy.change", "success", target_type=SETTINGS,
			details={"operation": "update", "changes": changes},
		), force=True)
