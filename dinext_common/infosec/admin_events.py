"""Audit native account, privilege and credential administration."""

from __future__ import annotations

import json
from contextlib import contextmanager
from functools import wraps
from threading import Lock
from uuid import uuid4
from zoneinfo import ZoneInfo

import frappe
from frappe.core.doctype.activity_log.feed import logout_feed
from frappe.core.doctype.user.user import User
from frappe.model import no_value_fields
from frappe.utils import cint, get_datetime, get_system_timezone

from dinext_common.infosec import deletion, identity, settings

_USER_FIELDS = tuple(
	"""
	enabled username email first_name middle_name last_name user_type role_profile_name module_profile
	login_after login_before simultaneous_sessions restrict_ip bypass_restrict_ip_check_if_2fa_enabled
""".split()
)
_USER_PERMISSION_FIELDS = (
	"user",
	"allow",
	"for_value",
	"applicable_for",
	"apply_to_all_doctypes",
	"is_default",
	"hide_descendants",
)
_RULE_FLAGS = tuple(
	"select read write create delete submit cancel amend report export import share print email".split()
)
_SYSTEM_FIELDS = tuple(
	"""
	session_expiry deny_multiple_sessions allow_consecutive_login_attempts allow_login_after_fail
	allow_login_using_mobile_number allow_login_using_user_name disable_user_pass_login dormant_days
	enable_two_factor_auth two_factor_method bypass_2fa_for_retricted_ip_users
	bypass_restrict_ip_check_if_2fa_enabled enable_password_policy minimum_password_score
	force_user_to_reset_password logout_on_password_reset login_with_email_link login_with_email_link_expiry
	password_reset_limit reset_password_link_expiry_duration rate_limit_email_link_login
	apply_strict_user_permissions disable_document_sharing
""".split()
)
_DOCUMENT_FIELDS = {
	"Role": ("role_name", "disabled", "desk_access", "two_factor_auth"),
	"Role Profile": ("role_profile",),
	"Has Role": ("role", "parent", "parenttype"),
	"User Permission": _USER_PERMISSION_FIELDS,
	"Custom DocPerm": ("parent", "role", "permlevel", "if_owner", *_RULE_FLAGS),
	"Custom Role": ("page", "report"),
	"System Settings": _SYSTEM_FIELDS,
}
_DOCUMENT_KIND = {
	"Role": "identity.role",
	"Role Profile": "identity.role",
	"Has Role": "identity.permissions",
	"User Permission": "identity.permissions",
	"Custom DocPerm": "identity.permissions",
	"Custom Role": "identity.permissions",
	"System Settings": "policy.change",
}
_INSTALL_LOCK = Lock()
_installed = False


def _context(name):
	return getattr(frappe.local, f"information_security_{name}", None)


@contextmanager
def _using_context(name, value):
	key = f"information_security_{name}"
	previous = getattr(frappe.local, key, None)
	setattr(frappe.local, key, value)
	try:
		yield
	finally:
		setattr(frappe.local, key, previous)


def _safe_value(value):
	if value is None or type(value) is bool or (type(value) is int and -(2**31) <= value < 2**31):
		return value
	return _safe_text(str(value), 512)


def _safe_text(value, limit):
	return " ".join("".join(char if char.isprintable() else " " for char in value).split())[:limit] or None


def _text(value):
	if not isinstance(value, str):
		return None
	return _safe_text(value, 140)


def _field_changes(before, after, fields):
	before = before if before is not None else {}
	after = after if after is not None else {}
	changes = []
	for field in fields:
		old = _safe_value(before.get(field))
		new = _safe_value(after.get(field))
		if old != new:
			changes.append({"field": field, "before": old, "after": new})
	return changes


def account_change(before, after):
	changes = _field_changes(before, after, _USER_FIELDS)
	if before is None:
		return "create", changes
	if after is None:
		return "delete", changes
	if cint(before.get("enabled")) != cint(after.get("enabled")):
		return ("unblock" if cint(after.get("enabled")) else "block"), changes
	return "update", changes


def _roles(doc):
	return (
		sorted({role for row in (doc.get("roles") or ()) if (role := _text(row.get("role")))}) if doc else []
	)


def role_membership_changes(before, after):
	old, new = _roles(before), _roles(after)
	return [{"field": "roles", "before": old, "after": new}] if old != new else []


def _rule_map(rows):
	return {
		(row.role, cint(row.permlevel), cint(row.if_owner)): {
			field: cint(row.get(field)) for field in _RULE_FLAGS
		}
		for row in rows
	}


def permission_rule_changes(before, after):
	old, new = _rule_map(before), _rule_map(after)
	for identity in sorted(old.keys() | new.keys()):
		changes = _field_changes(old.get(identity), new.get(identity), _RULE_FLAGS)
		if changes:
			operation = "add" if identity not in old else "remove" if identity not in new else "update"
			yield identity, operation, changes


def _actor(doc=None):
	actor = (doc.flags.get("information_security_actor") if doc is not None else None) or _acting_user()
	if actor == "Guest" and _context("directory") and doc is not None and doc.doctype == "User":
		return doc.name
	return actor


def _acting_user():
	session = getattr(frappe.local, "session", None) or {}
	return (session.get("data") or {}).get("impersonated_by") or settings.current_user()


def _record(
	kind, doctype, name, operation, *, changes=None, actor=None, source=None, outcome="success",
	target_creation=None, context=None, response_status=None, force=False, **details,
):
	from dinext_common.infosec import recorder

	if changes is not None:
		details["changes"] = changes
	if not source:
		source = "directory" if _context("directory") else "application"
	event = recorder.make_event(
		kind,
		outcome,
		actor=actor or _acting_user(),
		target_type=doctype,
		target_name=_text(name),
		target_kind="doctype" if doctype == "DocType" else "document",
		target_creation=target_creation,
		details={"operation": operation, **details},
		source=source,
		context=context,
		response_status=response_status,
		independent_identity=outcome != "success",
	)
	if outcome == "success":
		return recorder.record_change(event)
	frappe.local.information_security_administration_observed = True
	try:
		return recorder.record_observation(event, force=True) if force else recorder.record_observation(event)
	except recorder.AuditUnavailable:
		# Keep Frappe's denial when neither audit path is available.
		return None


def _audit_membership(doctype, name, before, after, actor, *, target_creation=None, context=None):
	if not (changes := role_membership_changes(before, after)):
		return
	old, new = changes[0]["before"], changes[0]["after"]
	for operation, roles in (("add", sorted(set(new) - set(old))), ("remove", sorted(set(old) - set(new)))):
		for role in roles:
			changes = [
				{
					"field": "role",
					"before": role if operation == "remove" else None,
					"after": role if operation == "add" else None,
				}
			]
			_record(
				"identity.permissions",
				doctype,
				name,
				operation,
				changes=changes,
				actor=actor,
				mechanism=None,
				target_creation=target_creation,
				context=context,
			)


def _audit_account(doc, before, after):
	operation, changes = account_change(before, after)
	actor = _actor(doc)
	creation = doc.get("creation")
	context = identity.deleted_target_context(doc) if after is None else None
	if changes or operation in ("create", "delete") or _account_fields_changed(before, after):
		_record(
			"identity.user", doc.doctype, doc.name, operation, changes=changes, actor=actor,
			target_creation=creation, context=context,
		)
	_audit_membership("User", doc.name, before, after, actor, target_creation=creation, context=context)


def _account_fields_changed(before, after):
	return any(
		field.fieldtype not in no_value_fields
		and field.fieldtype != "Password"
		and before.get(field.fieldname) != after.get(field.fieldname)
		for field in after.meta.fields
	)


def _user_permission_rows(filters):
	return {
		row.name: row
		for row in frappe.db.get_values(
			"User Permission",
			filters,
			["name", "creation", *_USER_PERMISSION_FIELDS],
			as_dict=True,
			for_update=True,
			order_by=None,
		)
	}


def _record_user_permission_drop(rows, remaining, actor):
	for name in sorted(rows.keys() - remaining.keys()):
		doc = frappe._dict(doctype="User Permission", name=name, creation=rows[name].creation)
		_record(
			"identity.permissions",
			"User Permission",
			name,
			"delete",
			actor=actor,
			changes=_field_changes(rows[name], None, _USER_PERMISSION_FIELDS),
			target_creation=doc.creation,
			context=identity.deleted_target_context(doc),
		)
		# The native bulk operation bypasses Document.after_delete.
		identity.after_delete(doc)


def document_updated(doc, method=None):
	if not settings.is_enabled() or (doc.doctype == "Custom DocPerm" and _context("permission_manager")):
		return
	_before_after(doc, doc.get_doc_before_save(), doc)


def document_deleted(doc, method=None):
	if settings.is_enabled():
		_before_after(doc, doc, None)


def _before_after(doc, before, after):
	operation = "create" if before is None else "delete" if after is None else "update"
	actor = _actor(doc)
	changes = _field_changes(before, after, _DOCUMENT_FIELDS[doc.doctype])
	context = identity.deleted_target_context(doc) if after is None else None
	if changes or operation == "delete":
		_record(
			_DOCUMENT_KIND[doc.doctype], doc.doctype, doc.name, operation, changes=changes, actor=actor,
			target_creation=doc.creation, context=context,
		)
	if doc.doctype in {"Role Profile", "Custom Role"}:
		_audit_membership(doc.doctype, doc.name, before, after, actor, target_creation=doc.creation, context=context)
	if doc.doctype == "Role" and after is not None:
		for assignment in doc.flags.pop("information_security_disabled_assignments", ()):
			_record(
				"identity.permissions",
				assignment.parenttype,
				assignment.parent,
				"remove",
				actor=actor,
				mechanism="role_disabled",
				changes=[{"field": "role", "before": doc.name, "after": None}],
			)


def capture_role_disablement(doc, method=None):
	if not cint(doc.disabled) or not settings.is_enabled():
		return
	doc.flags.information_security_disabled_assignments = frappe.db.get_values(
		"Has Role",
		{"role": doc.name},
		["parent", "parenttype"],
		as_dict=True,
		for_update=True,
		order_by="name asc",
	)


def document_renamed(doc, method, old, new, merge=False):
	if not settings.is_enabled():
		return
	identity.after_rename(doc, method, old, new, merge)
	_record(
		"identity.user" if doc.doctype == "User" else _DOCUMENT_KIND[doc.doctype],
		doc.doctype,
		new,
		"merge" if merge else "rename",
		changes=[{"field": "name", "before": old, "after": new}],
		target_creation=doc.creation,
	)


def forced_logout_in_progress():
	return bool(_context("session_end"))


def _evict_session(sid):
	frappe.cache.hdel("session", sid)
	frappe.cache.hdel("last_db_session_update", sid)


def _session_metadata(sid):
	session = frappe.qb.DocType("Sessions")
	rows = (
		frappe.qb.from_(session)
		.select(session.user, session.sessiondata)
		.where(session.sid == sid)
		.for_update()
		.limit(1)
		.run(as_dict=True)
	)
	return rows[0] if rows else None


def _audit_session_end(sid, row, reason):
	from dinext_common.infosec import recorder
	from dinext_common.infosec.events import utc

	context = _context("session_end") or {}
	policy_limit = reason == "Logged In From Another Session"
	details = {
		"operation": "terminate",
		"initiator": context.get("initiator", "policy" if policy_limit else "operator"),
		"mechanism": context.get("mechanism", "session_limit" if policy_limit else "forced_logout"),
	}
	try:
		if started_at := frappe.safe_eval(row.sessiondata or "{}").get("creation"):
			started_at = get_datetime(started_at)
			if started_at.tzinfo is None:
				started_at = started_at.replace(tzinfo=ZoneInfo(get_system_timezone()))
			details["started_at"] = utc(started_at).isoformat()
	except (AttributeError, SyntaxError, ValueError, KeyError, frappe.ValidationError):
		pass
	recorder.record_change(
		recorder.make_event(
			"session.terminate",
			"success",
			actor=context.get("actor") or _acting_user(),
			target_type="User",
			target_name=row.user,
			target_kind="document",
			session_id=recorder.session_reference(sid),
			details=details,
		)
	)


def _transactional_end_session(sid, row, reason):
	_audit_session_end(sid, row, reason)
	logout_feed(row.user, reason)
	frappe.db.delete("Sessions", {"sid": sid})
	frappe.db.after_commit.add(lambda: _evict_session(sid))


def _all_user_sessions(user, reason):
	session = frappe.qb.DocType("Sessions")
	rows = (
		frappe.qb.from_(session)
		.select(session.sid, session.user, session.sessiondata)
		.where(session.user == user)
		.for_update()
		.run(as_dict=True)
	)
	for row in rows:
		_transactional_end_session(row.sid, row, reason)


def _native_session_end(native):
	@wraps(native)
	def end_session(sid=None, user=None, reason="Session Expired"):
		context = _context("session_end")
		known_forced = reason == "Force Logged out by the user"
		if not sid or frappe.flags.read_only or not (context or known_forced) or not settings.is_enabled():
			return native(sid, user, reason)
		row = _session_metadata(sid)
		if context and context.get("transactional"):
			if row:
				_transactional_end_session(sid, row, reason)
			return None
		if row:
			_audit_session_end(sid, row, reason)
		return native(sid, user, reason)

	return end_session


def _native_session_refresh(native):
	@wraps(native)
	def refresh(session, force=False):
		updated = native(session, force)
		# A concurrent deletion can commit while the native heartbeat is updating Redis.
		if updated and settings.is_enabled() and not _session_metadata(session.sid):
			_evict_session(session.sid)
		return updated

	return refresh


def _session_context(mechanism, actor=None, *, transactional=True, initiator="account_policy"):
	return _using_context(
		"session_end",
		{
			"initiator": initiator,
			"actor": actor or _acting_user(),
			"mechanism": mechanism,
			"transactional": transactional,
		},
	)


class AuditUser(User):
	def send_login_mail(self, subject, template, add_args, now=None, custom_template=None):
		from dinext_common.email_localization import email_language

		with email_language(self.name):
			return super().send_login_mail(subject, template, add_args, now=now, custom_template=custom_template)

	def insert(self, *args, **kwargs):
		from dinext_common.infosec.role_conflicts import lock_membership

		lock_membership()
		return super().insert(*args, **kwargs)

	def _save(self, *args, **kwargs):
		from dinext_common.infosec.role_conflicts import lock_membership

		lock_membership()
		return super()._save(*args, **kwargs)

	def validate(self):
		from dinext_common.infosec.role_conflicts import validate_membership

		super().validate()
		validate_membership(self)

	def check_enable_disable(self):
		if cint(self.enabled) or self.name in frappe.STANDARD_USERS or not settings.is_enabled():
			return super().check_enable_disable()
		actor = self.flags.information_security_actor = _acting_user()
		install_native_adapters()
		with _session_context("account_disabled", actor):
			_all_user_sessions(self.name, "Force Logged out by the user")
			return super().check_enable_disable()

	def on_update(self):
		if not settings.is_enabled():
			return super().on_update()
		install_native_adapters()
		with _session_context("account_update", _actor(self)):
			super().on_update()
		_audit_account(self, self.get_doc_before_save(), self)

	def on_trash(self):
		if self.name in frappe.STANDARD_USERS or not settings.is_enabled():
			return super().on_trash()
		try:
			deletion.begin_user_deletion(self.name)
		except deletion.ActiveUserSessions:
			_record("identity.user", "User", self.name, "delete", outcome="denied", mechanism="active_sessions")
			raise
		self.flags.information_security_actor = _actor(self)
		self.flags.information_security_deleted_user = {
			**{field: self.get(field) for field in _USER_FIELDS},
			"roles": [{"role": role} for role in _roles(self)],
		}
		permissions = _user_permission_rows({"user": self.name})
		install_native_adapters()
		with _session_context("account_deleted", _actor(self)):
			_all_user_sessions(self.name, "Force Logged out by the user")
			super().on_trash()
		_record_user_permission_drop(permissions, {}, _actor(self))

	def after_delete(self):
		if before := self.flags.pop("information_security_deleted_user", None):
			_audit_account(self, before, None)
			deletion.finish_user_deletion(self.name)

	def after_rename(self, old_name, new_name, merge=False):
		identity.after_rename(self, "after_rename", old_name, new_name, merge)
		if not settings.is_enabled():
			return super().after_rename(old_name, new_name, merge)
		install_native_adapters()
		with _session_context("account_renamed"):
			return super().after_rename(old_name, new_name, merge)


def _native_password_writer(native):
	@wraps(native)
	def update(user, pwd, doctype="User", fieldname="password", logout_all_sessions=False):
		if not user or doctype != "User" or fieldname != "password" or not settings.is_enabled():
			return native(user, pwd, doctype, fieldname, logout_all_sessions)
		from frappe.sessions import clear_sessions

		mechanism = _context("password_method") or "local_password"
		actor = _acting_user()
		if actor == "Guest" and mechanism == "reset_link":
			actor = user
		result = native(user, pwd, doctype, fieldname, False)
		_record("identity.password", "User", user, "change", actor=actor, mechanism=mechanism)
		if logout_all_sessions:
			with _session_context("password_changed", actor):
				clear_sessions(user=user, keep_current=True, force=True)
		return result

	return update


def _native_clear_all(native):
	@wraps(native)
	def clear_all(reason=None):
		with _session_context("clear_all_sessions", transactional=False, initiator="operator"):
			return native(reason)

	return clear_all


def install_native_adapters(*args, **kwargs):
	"""Wrap the commit-sensitive Frappe methods once per process."""
	global _installed
	with _INSTALL_LOCK:
		if _installed:
			return
		from frappe import auth, sessions
		from frappe.core.doctype.user import user
		from frappe.utils import password

		end_session = _native_session_end(sessions.delete_session)
		sessions.delete_session = auth.delete_session = end_session
		sessions.Session.update = _native_session_refresh(sessions.Session.update)
		sessions.clear_all_sessions = _native_clear_all(sessions.clear_all_sessions)
		password.update_password = user._update_password = _native_password_writer(password.update_password)
		_installed = True


@frappe.whitelist(allow_guest=True, methods=["POST"])
def update_password(
	new_password: str, logout_all_sessions: int = 0, key: str | None = None, old_password: str | None = None
):
	from frappe.core.doctype.user.user import update_password as native

	install_native_adapters()
	mechanism = "reset_link" if key else "current_password"
	with _using_context("password_method", mechanism):
		return native(new_password, logout_all_sessions, key, old_password)


@frappe.whitelist(allow_guest=True)
def login_via_directory():
	from frappe.integrations.doctype.ldap_settings.ldap_settings import login

	install_native_adapters()
	with _using_context("directory", True):
		return login()


@frappe.whitelist()
def reset_directory_password(user: str, password: str, logout: int):
	from frappe.integrations.doctype.ldap_settings.ldap_settings import reset_password as native

	if not settings.is_enabled():
		return native(user, password, logout)
	from dinext_common.infosec import recorder

	frappe.only_for("System Manager")
	actor = _acting_user()
	request_id = uuid4().hex
	details = {"operation": "change", "mechanism": "directory_password"}

	def observe(outcome):
		recorder.record_observation(
			recorder.make_event(
				"identity.password",
				outcome,
				actor=actor,
				target_type="User",
				target_name=_text(user),
				target_kind="document",
				source="directory",
				request_id=request_id,
				external_id=f"{request_id}:{outcome}",
				details=details,
				independent_identity=True,
			)
		)

	observe("pending")
	try:
		result = native(user, password, 0)
	except (frappe.PermissionError, frappe.ValidationError):
		try:
			observe("failure")
		except recorder.AuditUnavailable:
			pass
		frappe.local.information_security_administration_observed = True
		raise
	observe("success")
	if logout:
		from frappe.sessions import clear_sessions

		install_native_adapters()
		with _session_context("directory_password_changed", actor, transactional=False):
			clear_sessions(user=user, force=True)
	return result


def _get_permission_rules(doctype):
	fields = ["role", "permlevel", "if_owner", *_RULE_FLAGS]
	filters = {"parent": doctype}
	if custom := frappe.db.get_values("Custom DocPerm", filters, fields, as_dict=True, for_update=True):
		return custom, True
	return frappe.db.get_values("DocPerm", filters, fields, as_dict=True, for_update=True), False


def _manage_permissions(native, doctype, operation, *args):
	if not settings.is_enabled():
		return native(doctype, *args)
	try:
		# Keep the same authority as the upstream manager before reading any rules.
		frappe.only_for("System Manager")
		frappe.db.get_value("DocType", doctype, "name", for_update=True)
		before, customized = _get_permission_rules(doctype)
		with _using_context("permission_manager", True):
			result = native(doctype, *args)
	except frappe.PermissionError:
		_record("identity.permissions", "DocType", doctype, operation, outcome="denied")
		raise
	after, still_customized = _get_permission_rules(doctype)
	if (
		not _record_permission_rules(doctype, before, after, "permission_manager")
		and customized != still_customized
	):
		_record("identity.permissions", "DocType", doctype, operation, mechanism="permission_manager")
	return result


def _record_permission_rules(doctype, before, after, mechanism):
	count = 0
	for (role, permlevel, if_owner), action, changes in permission_rule_changes(before, after):
		identity = [
			{"field": "role", "before": role, "after": role},
			{"field": "permlevel", "before": permlevel, "after": permlevel},
			{"field": "if_owner", "before": if_owner, "after": if_owner},
		]
		_record(
			"identity.permissions",
			"DocType",
			doctype,
			action,
			changes=[*identity, *changes],
			mechanism=mechanism,
		)
		count += 1
	return count


def audit_standard_permissions(doc, method=None):
	if not cint(doc.custom) or not settings.is_enabled():
		return
	old = doc.get_doc_before_save()
	_record_permission_rules(doc.name, old.permissions if old else (), doc.permissions, "doctype_permissions")


@frappe.whitelist()
def add_permission(parent: str, role: str, permlevel: int):
	from frappe.core.page.permission_manager.permission_manager import add

	return _manage_permissions(add, parent, "add", role, permlevel)


@frappe.whitelist()
def update_permission(
	doctype: str,
	role: str,
	permlevel: int,
	ptype: str,
	value: str | int | None = None,
	if_owner: str | int = 0,
):
	from frappe.core.page.permission_manager.permission_manager import update

	return _manage_permissions(update, doctype, "update", role, permlevel, ptype, value, if_owner)


@frappe.whitelist()
def remove_permission(doctype: str, role: str, permlevel: int, if_owner: str | int = 0):
	from frappe.core.page.permission_manager.permission_manager import remove

	return _manage_permissions(remove, doctype, "remove", role, permlevel, if_owner)


@frappe.whitelist()
def reset_permissions(doctype: str):
	from frappe.core.page.permission_manager.permission_manager import reset

	return _manage_permissions(reset, doctype, "reset")


def _modify_user_permissions(native, user, doctype, args, extra=None):
	if not settings.is_enabled():
		return native(*args)
	filters = {"user": user, "allow": doctype, **(extra or {})}
	try:
		frappe.only_for("System Manager")
		frappe.db.get_value("User", user, "name", for_update=True)
		before = _user_permission_rows(filters)
		result = native(*args)
	except frappe.PermissionError:
		_record("identity.permissions", "User", user, "change", outcome="denied")
		raise
	_record_user_permission_drop(before, _user_permission_rows(filters), _acting_user())
	return result


@frappe.whitelist()
def clear_user_permissions(user: str, for_doctype: str):
	from frappe.core.doctype.user_permission.user_permission import clear_user_permissions as native

	return _modify_user_permissions(native, user, for_doctype, (user, for_doctype))


@frappe.whitelist()
def add_user_permissions(data: str | dict):
	from frappe.core.doctype.user_permission.user_permission import add_user_permissions as native

	values = frappe.parse_json(data)
	return _modify_user_permissions(
		native,
		values.get("user"),
		values.get("doctype"),
		(data,),
		{"for_value": values.get("docname")},
	)


def failed_administration(request, response=None):
	status = getattr(response, "status_code", 0)
	if status < 400 or _context("administration_observed") or not settings.is_enabled():
		return
	from dinext_common.infosec.access_events import request_target, route_command

	params = getattr(frappe.local, "form_dict", None) or {}
	command = route_command(request.path, params)
	outcome = "denied" if status in {401, 403, 404, 410} else "failure"
	if command in {
		"frappe.core.doctype.user.user.update_password",
		"frappe.integrations.doctype.ldap_settings.ldap_settings.reset_password",
	}:
		directory = command.endswith("ldap_settings.reset_password")
		actor = settings.current_user()
		_record(
			"identity.password",
			"User",
			params.get("user") if directory else (actor if actor != "Guest" else None),
			"change",
			outcome=outcome,
			mechanism="directory_password"
			if directory
			else ("reset_link" if params.get("key") else "current_password"),
			source="directory" if directory else "auth",
			response_status=status,
		)
		return
	if command in {"frappe.client.insert", "frappe.client.save"}:
		doc = params.get("doc")
		if isinstance(doc, str):
			try:
				doc = json.loads(doc)
			except ValueError:
				return
		if isinstance(doc, dict):
			_record_failed_document(
				doc.get("doctype"), doc.get("name"), command.rsplit(".", 1)[-1], outcome, "rest", status,
			)
		return
	if target := request_target(request.path, request.method, params):
		if target.kind == "DocType" and target.operation in {"create", "write", "delete"}:
			_record_failed_document(target.type, target.name, target.operation, outcome, target.channel, status)


def _record_failed_document(doctype, name, operation, outcome, channel, response_status):
	if not isinstance(doctype, str):
		return
	if kind := ("identity.user" if doctype == "User" else _DOCUMENT_KIND.get(doctype)):
		_record(kind, doctype, name, operation, outcome=outcome, source=channel, response_status=response_status)
	elif operation == "delete" and doctype and settings.archives(doctype):
		_record(
			"object.delete", _text(doctype), name, operation, outcome=outcome, source=channel,
			response_status=response_status,
		)
