# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

from dataclasses import dataclass
from datetime import datetime
from threading import Lock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.sessions import Session, delete_session
from frappe.twofactor import get_verification_method
from frappe.utils import get_system_timezone

from dinext_common.infosec import journal
from dinext_common.infosec.access_events import route_command, selector, suppress_response
from dinext_common.infosec.events import digest
from dinext_common.infosec.recorder import (
	AuditUnavailable,
	make_event,
	record_change,
	record_observation,
	session_reference,
)
from dinext_common.infosec.request_context import current_request_context
from dinext_common.infosec.settings import is_enabled

_FACTORS = {"SMS", "OTP App", "Email"}
_LDAP_LOGIN = "frappe.integrations.doctype.ldap_settings.ldap_settings.login"
_SESSION_ADAPTER_LOCK = Lock()
_session_adapter_installed = False


@dataclass
class LoginTransaction:
	terminal_event: object | None = None


@dataclass
class LogoutTransaction:
	user: str
	sid: str
	created: str | None
	attempted: bool = False
	committed: bool = False
	context: dict | None = None

	def confirm(self):
		self.committed = True


class AuthenticationAuditUnavailable(frappe.AuthenticationError):
	http_status_code = 503


def is_login(path, params):
	return route_command(path, params) in {"login", _LDAP_LOGIN}


def login_details(params, user, factor=None, *, mechanism="password"):
	details = {"login": selector(params.get("usr")) or selector(user) or "unknown", "method": mechanism}
	if factor in _FACTORS:
		details["factor"] = factor
		details["phase"] = "verification" if params.get("otp") else "challenge"
	return details


def login_result(status, body):
	if status >= 400:
		return "session.login", "denied" if status in {401, 403, 417} else "failure"
	if body.get("verification") and body.get("tmp_id"):
		return "session.second_factor", "pending"
	if body.get("message") == "Password Reset":
		return "session.login", "pending"
	return None


def _login_event(user, outcome, *, kind="session.login", session_id=None, external_id=None,
	response_status=None, independent_identity=False, result_code=None):
	form = getattr(frappe.local, "form_dict", None) or {}
	request = getattr(frappe.local, "request", None)
	interactive = request is not None and is_login(request.path, form)
	factor = get_verification_method() if interactive and form.get("otp") else None
	verification = (getattr(frappe.local, "response", None) or {}).get("verification")
	if isinstance(verification, dict) and not factor:
		factor = verification.get("method")
	mechanism = "delegated"
	if interactive:
		mechanism = "ldap" if route_command(request.path, form) == _LDAP_LOGIN else "password"
	details = login_details(form, user, factor, mechanism=mechanism)
	context = {"auth_method": mechanism}
	if result_code:
		context["result_code"] = result_code
	return make_event(
		kind,
		outcome,
		actor=user if user and outcome in {"pending", "success"} else "Guest",
		target_type="User",
		target_name=details["login"],
		source="auth",
		session_id=session_id,
		external_id=external_id,
		details=details,
		context=context, target_kind="document", response_status=response_status,
		independent_identity=independent_identity,
	)


def unavailable():
	frappe.throw(_("Security audit is temporarily unavailable."), AuthenticationAuditUnavailable)


def _session_transaction():
	return getattr(frappe.local, "information_security_login", None)


def _insert_session_with_audit(native, session):
	state = _session_transaction()
	if not state or not (reference := session_reference(session.sid)):
		return native(session)
	success = _login_event(session.user, "success", session_id=reference, external_id=f"login:{reference}")
	try:
		# Frappe commits this write together with Sessions inside Session.start.
		record_change(success)
	except AuditUnavailable:
		record_observation(
			_login_event(session.user, "pending", session_id=reference, external_id=f"login-pending:{reference}")
		)
		state.terminal_event = success
	return native(session)


def _install_session_adapter():
	global _session_adapter_installed
	with _SESSION_ADAPTER_LOCK:
		if _session_adapter_installed:
			return
		native = Session.insert_session_record

		def insert_session_record(session):
			return _insert_session_with_audit(native, session)

		Session.insert_session_record = insert_session_record
		_session_adapter_installed = True


def before_login(login_manager):
	if login_manager.user in {"Guest", None} or not is_enabled():
		return
	try:
		record_observation(_login_event(login_manager.user, "pending", independent_identity=True))
	except AuditUnavailable:
		unavailable()
	from dinext_common.infosec.admin_events import install_native_adapters
	from dinext_common.infosec.deletion import guard_session_admission

	install_native_adapters()
	guard_session_admission(login_manager)
	_install_session_adapter()
	frappe.local.information_security_login = LoginTransaction()


def session_created(login_manager):
	if login_manager.user in {"Guest", None} or not is_enabled():
		return
	sid = frappe.session.sid
	try:
		state = _session_transaction()
		if state is None:
			record_observation(_login_event(login_manager.user, "success", session_id=session_reference(sid),
				independent_identity=True))
		elif state.terminal_event is not None:
			record_observation(state.terminal_event)
	except AuditUnavailable:
		# Frappe has committed the session already. Remove it before returning any credentials.
		try:
			delete_session(sid, user=login_manager.user, reason="Security audit unavailable")
		finally:
			login_manager.clear_cookies()
			unavailable()
	finally:
		from dinext_common.infosec.deletion import release_session_admission

		if getattr(frappe.local, "request", None) is None:
			release_session_admission(login_manager)
	frappe.local.infosec_login_final = True


def reconcile_login_intents():
	"""Confirm reserve admissions that reached native storage before a worker stopped."""
	for table in (journal.INTAKE, journal.JOURNALS["application"]):
		cursor_key = f"information_security_login_recovery:{table}"
		filters = {"kind": "session.login", "outcome": "pending", "external_id": ["like", "login-pending:%"]}
		if cursor := frappe.cache.get_value(cursor_key):
			filters["name"] = [">", cursor]
		batch = frappe.get_all(
			table,
			filters=filters,
			fields=["name", "actor", "session_id"],
			limit=250,
			order_by="name asc",
		)
		for row in batch:
			reference = row.session_id
			if journal.get_event(digest(["auth", f"login:{reference}"])):
				continue
			sessions = frappe.qb.DocType("Sessions")
			session_ids = frappe.qb.from_(sessions).select(sessions.sid).where(sessions.user == row.actor).run(pluck=True)
			if not any(session_reference(sid) == reference for sid in session_ids):
				continue
			pending = journal.get_event(row.name)
			if pending:
				record_observation(make_event(
					"session.login", "success", actor=pending.actor, source="auth",
					target_type=pending.target_type, target_name=pending.target_name, details=pending.details,
					session_id=reference, external_id=f"login:{reference}", request_id=pending.request_id,
					context=(pending.context or {}) | {"result_code": "success"}, independent_identity=True,
				), force=True)
		if len(batch) == 250:
			frappe.cache.set_value(cursor_key, batch[-1].name, expires_in_sec=900)
		else:
			frappe.cache.delete_value(cursor_key)


def activity_log_inserted(doc, method=None):
	if doc.operation == "Logout" and doc.status == "Success":
		logout = getattr(frappe.local, "infosec_logout", None)
		if logout and doc.user == logout.user and not logout.attempted:
			logout.attempted = True
			try:
				# Native delete_session inserts this Activity Log before deleting and committing Sessions.
				record_change(_logout_event(logout, "success"), force=True)
				frappe.db.after_commit.add(logout.confirm)
			except Exception:
				pass  # The request can still finish logging out and use independent audit storage.
		return
	if doc.operation != "Login" or doc.status != "Failed" or not is_enabled():
		return
	request = getattr(frappe.local, "request", None)
	form = getattr(frappe.local, "form_dict", None) or {}
	if request is not None and is_login(request.path, form):
		# The response hook records this native failure after the HTTP status is known.
		frappe.local.infosec_failed_login = (doc.user,)
		return
	try:
		record_observation(_login_event(doc.user, "denied", independent_identity=True,
			result_code="credentials_denied"))
		frappe.local.infosec_login_final = True
	except AuditUnavailable:
		# Authentication has already been denied. The request callback can retry the observation.
		pass


def before_logout(login_manager):
	session = getattr(frappe.local, "session", None)
	if not session or session.user in {"Guest", None} or not session.sid or not is_enabled():
		return
	from dinext_common.infosec.admin_events import forced_logout_in_progress

	if forced_logout_in_progress():
		return
	from dinext_common.infosec.identity import event_context

	identity = event_context("session.logout", "success", actor=session.user, source="auth",
		target_type="User", target_name=session.user, target_kind="document", independent=True)
	frappe.local.infosec_logout = LogoutTransaction(
		session.user, session.sid, (session.data or {}).get("creation"),
		context=identity | current_request_context(),
	)


def _logout_event(logout, outcome, *, response_status=None, independent_identity=False):
	details = {"login": logout.user}
	if logout.created:
		try:
			created_time = datetime.fromisoformat(str(logout.created))
			if created_time.tzinfo is None:
				created_time = created_time.replace(tzinfo=ZoneInfo(get_system_timezone()))
			details["started_at"] = created_time.isoformat()
		except (ValueError, ZoneInfoNotFoundError):
			pass
	reference = session_reference(logout.sid)
	return make_event(
		"session.logout", outcome, actor=logout.user, target_type="User", target_name=logout.user,
		source="auth", session_id=reference, details=details,
		external_id=f"logout:{reference}" if outcome == "success" and reference else None,
		context=logout.context, target_kind="document", response_status=response_status,
		independent_identity=independent_identity,
	)


def after_request(request, response=None):
	logout = getattr(frappe.local, "infosec_logout", None)
	if logout and logout.attempted and not logout.committed:
		try:
			sessions = frappe.qb.DocType("Sessions")
			active = frappe.qb.from_(sessions).select(sessions.sid).where(sessions.sid == logout.sid).limit(1).run()
			record_observation(_logout_event(logout, "failure" if active else "success",
				response_status=getattr(response, "status_code", None), independent_identity=True), force=True)
		except Exception:
			pass  # Log out even if neither audit storage path can accept the event.
	form = getattr(frappe.local, "form_dict", None) or {}
	failed = getattr(frappe.local, "infosec_failed_login", None)
	if (failed is None and not is_login(request.path, form)) or getattr(frappe.local, "infosec_login_final", False):
		return
	if not is_enabled():
		return
	body = getattr(frappe.local, "response", None) or {}
	status = getattr(response, "status_code", None)
	result = ("session.login", "denied") if failed else login_result(status or 500, body)
	if not result:
		return
	kind, outcome = result
	manager = getattr(frappe.local, "login_manager", None)
	user = failed[0] if failed else getattr(manager, "user", None)
	result_code = "credentials_denied" if failed else None
	if outcome == "pending":
		result_code = "mfa_challenge" if kind == "session.second_factor" else "password_reset_required"
	try:
		record_observation(_login_event(user, outcome, kind=kind,
			response_status=status, independent_identity=True,
			result_code=result_code))
	except AuditUnavailable:
		if outcome == "pending" and response is not None:
			suppress_response(response)
