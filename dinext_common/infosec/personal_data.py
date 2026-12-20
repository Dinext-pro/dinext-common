"""Desk navigation and private reads for personal data self-service."""

from datetime import datetime

import frappe
from frappe import _
from pypika.enums import Order

from dinext_common.infosec import privacy_consent as consent
from dinext_common.infosec import privacy_export, privacy_settings

HISTORY_PAGE_SIZE = 25


def add_navbar_item(bootinfo):
	# Desk reads Navbar Settings again after this hook. Its cached copy is request-local.
	navbar = frappe.get_cached_doc("Navbar Settings")
	bootinfo.navbar_settings = navbar
	items = navbar.get("settings_dropdown") or []
	configured = [item for item in items if (item.route or "").rstrip("/") == privacy_settings.DESK_PAGE]
	controls = privacy_settings.resources_enabled()
	available = controls or privacy_settings.subject_exports_enabled()
	if available and privacy_settings.desk_user() and not consent.impersonated():
		bootinfo.dinext_privacy_consent_notice = controls and consent.has_desk_notice()
		if not configured:
			navbar.append("settings_dropdown", {
				"item_label": "My Personal Data", "item_type": "Route", "route": privacy_settings.DESK_PAGE,
			})
	elif configured:
		navbar.settings_dropdown = [item for item in items if item not in configured]


def _desk_subject():
	frappe.local.audit_private_response = True
	user = consent.require_subject()
	if not privacy_settings.desk_user(user):
		raise frappe.PermissionError
	return user


def _history_subject():
	user = _desk_subject()
	if not privacy_settings.resources_enabled():
		raise frappe.PermissionError
	return consent.subject_reference(user)


def _reminder_owner(subject):
	return f"__dinext_privacy_reminders:{subject}"


def _current_consents(user, reminder_only):
	rows = consent.personal_terms(user, include_terms=True)
	pending = [row.policy for row in rows if not row.action]
	muted = {}
	if pending:
		muted = dict(frappe.get_all(
			"DefaultValue",
			filters={"parent": _reminder_owner(consent.subject_reference(user)), "defkey": ["in", pending]},
			fields=["defkey", "defvalue"],
			as_list=True,
		))
	for row in rows:
		row.reminder_suppressed = muted.get(row.policy) == row.version
	return [row for row in rows if not row.action and not row.reminder_suppressed] if reminder_only else rows


@frappe.whitelist(methods=["GET"])
def get_summary(reminder_only: bool = False):
	user = _desk_subject()
	controls = privacy_settings.resources_enabled()
	exports = privacy_settings.subject_exports_enabled()
	desk_notice = reminder_only and consent.has_desk_notice()
	consents = _current_consents(user, reminder_only) if controls and (not reminder_only or desk_notice) else []
	if desk_notice:
		frappe.local.cookie_manager.delete_cookie(consent.NOTICE_COOKIE)
	return {
		"privacy_controls": controls,
		"subject_exports": exports,
		"consents": consents,
		"requests": privacy_export.recent_requests() if exports and not reminder_only else [],
	}


@frappe.whitelist(methods=["POST"])
def set_consent_reminder(policy: str, version: str, suppressed: bool):
	user = _desk_subject()
	if not privacy_settings.resources_enabled():
		raise frappe.PermissionError
	_policy_head, subject, last = consent.lock_current_decision(user, policy, version)
	if last:
		raise frappe.TimestampMismatchError(_("The consent decision changed. Reload the terms before continuing."))
	frappe.defaults.set_default(policy, version if suppressed else None, _reminder_owner(subject))
	return {"reminder_suppressed": suppressed}


def _history_boundary(cursor):
	try:
		values = frappe.parse_json(cursor)
		creation = datetime.fromisoformat(values["creation"])
		name = values["name"]
		if creation.tzinfo is None and isinstance(name, str) and 0 < len(name) <= 140:
			return creation, name
	except (KeyError, TypeError, ValueError):
		pass
	raise frappe.ValidationError(_("Invalid consent history cursor."))


@frappe.whitelist(methods=["GET"])
def get_consent_history(cursor: str | dict | None = None):
	subject = _history_subject()
	decision = frappe.qb.DocType(consent.DECISION)
	version = frappe.qb.DocType(consent.VERSION)
	query = (
		frappe.qb.from_(decision)
		.left_join(version).on(decision.version == version.name)
		.select(decision.name, decision.creation, decision.policy, decision.action, version.purpose,
			version.revision.as_("version_number"))
		.where(decision.subject_id == subject)
		.orderby(decision.creation, order=Order.desc)
		.orderby(decision.name, order=Order.desc)
		.limit(HISTORY_PAGE_SIZE + 1)
	)
	if cursor is not None:
		creation, name = _history_boundary(cursor)
		query = query.where((decision.creation < creation) | ((decision.creation == creation) & (decision.name < name)))
	result = query.run(as_dict=True)
	rows = result[:HISTORY_PAGE_SIZE]
	boundary = rows[-1] if len(result) > HISTORY_PAGE_SIZE else None
	return {
		"rows": rows,
		"next_cursor": {"creation": str(boundary.creation), "name": boundary.name} if boundary else None,
	}


@frappe.whitelist(methods=["GET"])
def get_consent_terms(decision_name: str):
	subject = _history_subject()
	version = frappe.db.get_value(consent.DECISION, {"name": decision_name, "subject_id": subject}, "version")
	if not version:
		raise frappe.PermissionError
	return frappe.db.get_value(consent.VERSION, version, ["purpose", "terms", "revision"], as_dict=True)
