"""Published consent terms, authenticated decisions and server-side admission."""

import re

import frappe
from frappe import _
from frappe.query_builder.functions import Max
from frappe.utils import now_datetime

from dinext_common.infosec import privacy_settings, settings

POLICY = "Privacy Consent Policy"
VERSION = "Privacy Consent Version"
DECISION = "Privacy Consent Decision"
ROLE = "Privacy Consent Role"
RESOURCE = "Privacy Consent Resource"
NOTICE_COOKIE = "dinext_consent_notice"
WEBSITE_NOTICE = "1"
DESK_NOTICE = "desk"


def resources_enabled():
	return privacy_settings.resources_enabled()


def require_manager():
	if not settings.can("policy"):
		raise frappe.PermissionError(_("The Information Security Policy Manager role is required."))


def immutable(*args, **kwargs):
	raise frappe.PermissionError(_("This privacy record is immutable."))


def impersonated():
	data = getattr(frappe.session, "data", None) or {}
	return bool(data.get("impersonated_by") or getattr(frappe.local, "infosec_impersonator", None))


def require_subject():
	user = frappe.session.user
	if not user or user in {"Guest", "System"} or impersonated():
		raise frappe.PermissionError(_("Use your own authenticated account to manage consent."))
	return user


def subject_reference(user):
	from dinext_common.infosec import privacy_events

	value = privacy_events.opaque_reference("User", user)
	if not value:
		raise frappe.PermissionError(_("The account identity could not be verified."))
	return value


def transition_needed(previous, revision, expected, requested):
	if isinstance(expected, str) and re.fullmatch(r"[0-9]{1,10}", expected):
		expected = int(expected)
	if type(expected) is not int or expected < 0 or requested not in ("accept", "withdraw"):
		raise frappe.ValidationError(_("Invalid consent decision."))
	if requested == previous and expected in (revision, revision - 1):
		return False
	if expected != revision:
		raise frappe.TimestampMismatchError(_("The consent decision changed. Reload the terms before continuing."))
	return True


def applicable_versions(user, resource=None, *, include_terms=False):
	"""Select only the current version of each policy, scoped to its audience."""
	policy = frappe.qb.DocType(POLICY)
	version = frappe.qb.DocType(VERSION)
	role = frappe.qb.DocType(ROLE)
	resource_row = frappe.qb.DocType(RESOURCE)
	query = (
		frappe.qb.from_(policy)
		.join(version).on(policy.active_version == version.name)
		.join(role).on(role.parent == version.name)
		.select(policy.name.as_("policy"), version.name.as_("version"), version.revision)
		.where((version.docstatus == 1) & (role.role.isin(frappe.get_roles(user))))
		.distinct().orderby(policy.name)
	)
	if resource is not None:
		query = query.join(resource_row).on(resource_row.parent == version.name).where(resource_row.resource == resource)
	if include_terms:
		query = query.select(version.purpose, version.terms)
	return query.run(as_dict=True)


def decisions(subject_id, versions):
	"""Return one current transition per applicable version, independent of history length."""
	decision = frappe.qb.DocType(DECISION)
	current = (
		frappe.qb.from_(decision).select(decision.version, Max(decision.revision).as_("revision"))
		.where((decision.subject_id == subject_id) & decision.version.isin(versions))
		.groupby(decision.version)
	).as_("current_decisions")
	rows = (
		frappe.qb.from_(decision).join(current)
		.on((current.version == decision.version) & (current.revision == decision.revision))
		.select(decision.version, decision.action, decision.revision)
		.where(decision.subject_id == subject_id).run(as_dict=True)
	)
	return {row.version: row for row in rows}


def personal_terms(user, resource=None, *, include_terms=False):
	versions = applicable_versions(user, resource, include_terms=include_terms)
	if versions:
		latest = decisions(subject_reference(user), [row.version for row in versions])
		for row in versions:
			last = latest.get(row.version)
			row.update(action=last.action if last else None, decision_revision=last.revision if last else 0)
	return versions


def enforce_consent(resource_name):
	user = frappe.session.user
	if not resources_enabled() or not user or user in {"Guest", "System"}:
		return
	if any(row.action != "accept" for row in personal_terms(user, resource_name)):
		raise frappe.PermissionError(consent_required_message())


def consent_required_message(route=None):
	route = route or privacy_settings.page_for(privacy_settings.CONSENT_PAGE)
	return _("Review your privacy consents at {0} before using this resource.").format(route)


def prompt_after_login(login_manager):
	request = getattr(frappe.local, "request", None)
	cookies = getattr(frappe.local, "cookie_manager", None)
	if not request or cookies is None:
		return
	user = login_manager.user
	if user and user not in {"Guest", "System"} and resources_enabled() and not impersonated():
		if any(not row.action for row in personal_terms(user)):
			notice = DESK_NOTICE if privacy_settings.desk_user(user) else WEBSITE_NOTICE
			cookies.set_cookie(NOTICE_COOKIE, notice, httponly=True)
			return
	if request.cookies.get(NOTICE_COOKIE):
		cookies.delete_cookie(NOTICE_COOKIE)


def has_desk_notice():
	request = getattr(frappe.local, "request", None)
	return bool(request and request.cookies.get(NOTICE_COOKIE) == DESK_NOTICE)


def after_request(request, response=None):
	if response is None:
		return
	path = request.path.rstrip("/")
	if path in {privacy_settings.CONSENT_PAGE, privacy_settings.DESK_PAGE} or getattr(
		frappe.local, "privacy_consent_response", False,
	):
		response.headers["Cache-Control"] = "private, no-store"
		response.vary.add("Cookie")
	if (
		request.cookies.get(NOTICE_COOKIE) != WEBSITE_NOTICE or request.method != "GET" or response.mimetype != "text/html"
		or path in {privacy_settings.DOWNLOAD_PAGE, "/logout", "/login"} or path in privacy_settings.NATIVE_REQUEST_PATHS
		or path.startswith(("/api/", "/assets/", "/files/", "/private/", "/backups/"))
		or response.headers.get("Content-Disposition")
		or not frappe.session.user or frappe.session.user in {"Guest", "System"}
	):
		return
	if privacy_settings.desk_user() or path == privacy_settings.CONSENT_PAGE:
		response.delete_cookie(NOTICE_COOKIE)
		return
	if path == "/app" or path.startswith("/app/"):
		return
	# A protected first visit has already been withheld and audited as denied.
	denied_visit = response.status_code == 403 and getattr(frappe.local, "privacy_consent_denied", False)
	ordinary_visit = response.status_code == 200 and not getattr(frappe.local, "privacy_matches", None)
	if not (ordinary_visit or denied_visit):
		return
	response.set_data(b"")
	response.status_code = 303
	response.headers["Location"] = privacy_settings.CONSENT_PAGE
	response.headers["Cache-Control"] = "private, no-store"
	response.vary.add("Cookie")
	response.delete_cookie(NOTICE_COOKIE)


def account_menu(context):
	if context.get("path") != "me" or frappe.session.user in {"Guest", "System"}:
		return
	links = []
	if resources_enabled():
		links.append({"title": _("Privacy consents"), "route": privacy_settings.CONSENT_PAGE})
	if privacy_settings.subject_exports_enabled():
		links.append({"title": _("Personal Data Downloads"), "route": privacy_settings.DOWNLOAD_PAGE})
	if links and not privacy_settings.desk_user():
		context.sidebar_items = [*(context.get("sidebar_items") or []), *links]


def _decision_name(subject_id, version, revision):
	from hashlib import sha256

	return sha256(f"{subject_id}/{version}/{revision}".encode()).hexdigest()


def lock_current_decision(user, policy, version):
	"""Lock the publication and read the user's latest decision for that version."""
	# A user's decisions serialize. Publication locks the policy row exclusively.
	frappe.db.get_value("User", user, "name", for_update=True)
	head = frappe.db.get_value(POLICY, policy, ["active_version", "revision"], for_update=True, as_dict=True)
	if not head or not head.active_version or head.active_version != version:
		raise frappe.TimestampMismatchError(_("A new policy version is available. Reload the terms."))
	if not frappe.db.exists(ROLE, {"parent": version, "role": ["in", frappe.get_roles(user)]}):
		raise frappe.PermissionError
	subject = subject_reference(user)
	last = frappe.db.get_value(
		DECISION, {"subject_id": subject, "version": version}, ["action", "revision"],
		as_dict=True, for_update=True, order_by="revision desc",
	)
	return head, subject, last


@frappe.whitelist(methods=["POST"])
def set_decision(policy: str, version: str, action: str, expected_revision):
	from dinext_common.infosec import privacy_events

	frappe.local.privacy_consent_response = True
	user = require_subject()
	if not resources_enabled():
		raise frappe.PermissionError
	head, subject, last = lock_current_decision(user, policy, version)
	revision = last.revision if last else 0
	if transition_needed(last.action if last else None, revision, expected_revision, action):
		revision += 1
		# Only this service inserts a decision. Ordinary Document mutations are refused.
		# Native ownership metadata is administrative; the stable ID identifies the subject.
		doc = frappe.get_doc({
			"doctype": DECISION, "name": _decision_name(subject, version, revision),
			"subject_id": subject, "policy": policy, "version": version, "action": action,
			"revision": revision, "creation": now_datetime(),
			"owner": "Administrator", "modified_by": "Administrator",
		})
		doc.modified = doc.creation
		frappe.db.savepoint("privacy_consent_decision")
		try:
			doc.db_insert()
			privacy_events.record_consent(action, policy=policy, version=head.revision)
		except Exception:
			frappe.db.rollback(save_point="privacy_consent_decision")
			raise
		finally:
			frappe.db.release_savepoint("privacy_consent_decision")
	return {"action": action, "revision": revision}
