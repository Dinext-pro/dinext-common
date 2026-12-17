"""Synthetic browser fixtures for the Information Security workspace."""

import json
from datetime import timedelta

import frappe
from frappe import defaults, sessions, share
from frappe.desk.doctype.form_tour.form_tour import get_onboarding_ui_tours

from dinext_common.dinext_dashboard import layouts
from dinext_common.dinext_dashboard.providers.navigation import card_id
from dinext_common.infosec import journal, settings, workspace
from dinext_common.infosec import privacy_consent as consent
from dinext_common.infosec.deletion import SNAPSHOT
from dinext_common.infosec.privacy_access import invalidate_resources
from dinext_common.infosec.recorder import make_event
from dinext_common.tests.approval_audit_ui import _grant_fixture_read
from dinext_common.tests.ui_test_helpers import PASSWORD, _ensure_role, _ensure_user

PREFIX = "Audit Workspace Acceptance"
CUSTOM_DOCTYPE = f"{PREFIX} Object"
CLIENT_REPORT = f"{PREFIX} Report"
ROLE_PROFILE = f"{PREFIX} Reviewer"
KANBAN_READER_ROLE = f"{PREFIX} Kanban Reader"
CONSENT_POLICY = "audit-workspace-configuration"
CONSENT_POLICY_TO_CREATE = "audit-workspace-new-consent"
CONSENT_RESOURCE = "audit-workspace-consent-resource"
CONSENT_SOURCE_TITLE = f"{PREFIX} Consent Source"
PREPARED = "audit-workspace-legacy-prepared"
SNAPSHOT_ID = "audit-workspace-snapshot"
SNAPSHOT_TITLE = f"{PREFIX} deleted note"
GENERATION = "application-acceptance-workspace"
ADMIN_GENERATION = "administrative-acceptance-workspace"
SESSION = "acceptance-workspace-session"
REQUEST = "acceptance-workspace-request"
CATALOG_CHANGE = "infosec_workspace_acceptance_catalog_change"
USER_ROLES = {
	"auditor": (settings.AUDITOR_ROLE,),
	"auditor_revoke": (settings.AUDITOR_ROLE,),
	"russian": (settings.AUDITOR_ROLE,),
	"policy": (settings.POLICY_ROLE, KANBAN_READER_ROLE),
	"policy_russian": (settings.POLICY_ROLE,),
	"rotation": (settings.ARCHIVE_ROLE,),
	"layout": ("Workspace Manager",),
	"ordinary": (),
	"exporter": (settings.EXPORT_ROLE,),
	"auditor_exporter": (settings.AUDITOR_ROLE, settings.EXPORT_ROLE),
	"client": (),
}
USERS = {key: f"audit-workspace.{key}@example.invalid" for key in USER_ROLES}


def _guard():
	# bench execute has no HTTP caller. Do not expose fixture writers as Desk RPCs.
	local_test = frappe.local.site in {"localhost", "test_site"}
	ci_test = frappe.local.site == "ci.test" and frappe.conf.get("allow_tests")
	if not (local_test or ci_test) or frappe.session.user != "Administrator" or getattr(frappe.local, "request", None):
		raise frappe.PermissionError("Audit workspace fixtures require the local test administrator")


def _require_fixtures():
	_guard()
	if not frappe.db.exists("User", USERS["layout"]):
		raise frappe.DoesNotExistError("Seed audit workspace fixtures first")


def _save_policy(update):
	original_user = frappe.session.user
	frappe.set_user(USERS["policy"])
	try:
		policy = settings.get_settings()
		update(policy)
		policy.save(ignore_permissions=True)
	finally:
		frappe.set_user(original_user)


def _cleanup_customization():
	if any(row.target_type == CUSTOM_DOCTYPE for row in settings.get_settings().scope):
		_save_policy(lambda policy: policy.set("scope", [
			row for row in policy.scope if row.target_type != CUSTOM_DOCTYPE
		]))

	previous = json.loads(defaults.get_global_default(CATALOG_CHANGE) or "{}")
	if previous:
		rows = layouts.changes(layouts.get_layout(workspace.WORKSPACE, layouts.PUBLIC))
		for key, (old, fixture) in previous.items():
			if rows.get(key) == fixture:
				if old is None:
					rows.pop(key, None)
				else:
					rows[key] = old
		layouts.write(workspace.WORKSPACE, layouts.PUBLIC, rows)
	defaults.clear_default(key=CATALOG_CHANGE, parent="__default")


def cleanup():
	_guard()
	_cleanup_customization()
	versions = frappe.get_all(consent.VERSION, filters={"policy": CONSENT_POLICY_TO_CREATE}, pluck="name")
	if versions:
		for child in (consent.ROLE, consent.RESOURCE):
			frappe.db.delete(child, {"parent": ["in", versions]})
		frappe.db.delete(consent.VERSION, {"name": ["in", versions]})
	frappe.db.delete(consent.POLICY, {"name": ["in", (CONSENT_POLICY, CONSENT_POLICY_TO_CREATE)]})
	frappe.db.delete("Privacy Resource", {"name": CONSENT_RESOURCE})
	invalidate_resources()
	if source := frappe.db.get_value("Personal Data Source", {"source_title": CONSENT_SOURCE_TITLE}, "name"):
		frappe.db.delete("Personal Data Source Field", {"parent": source})
		frappe.db.delete("Personal Data Source", {"name": source})
	frappe.db.delete("Prepared Report", {"name": PREPARED})
	frappe.db.delete(SNAPSHOT, {"name": SNAPSHOT_ID})
	frappe.db.commit()
	for user in USERS.values():
		for attempt in range(2):
			try:
				if frappe.db.exists("User", user):
					sessions.clear_sessions(user=user, force=True)
					frappe.delete_doc("User", user, force=True, ignore_permissions=True)
					frappe.db.commit()
				break
			except (frappe.QueryTimeoutError, frappe.QueryDeadlockError):
				frappe.db.rollback()
				if attempt:
					raise
		frappe.clear_cache(user=user)
	for permission in ("DocPerm", "Custom DocPerm", "DocType Permission Condition"):
		frappe.db.delete(permission, {"role": KANBAN_READER_ROLE})
	frappe.db.delete("Role", {"name": KANBAN_READER_ROLE})
	frappe.clear_cache(doctype="Kanban Board")
	frappe.cache.delete_value("doctype_permission_map")
	for doctype, name in [("Role Profile", ROLE_PROFILE), ("Report", CLIENT_REPORT), ("DocType", CUSTOM_DOCTYPE)]:
		if frappe.db.exists(doctype, name):
			frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
	for doctype in (journal.INTAKE, *journal.JOURNALS.values()):
		frappe.db.delete(doctype, {"generation": ["in", [GENERATION, ADMIN_GENERATION]]})
	frappe.db.delete(journal.GENERATION, {"name": ["in", [GENERATION, ADMIN_GENERATION]]})
	frappe.db.commit()
	return {"cleaned": True}


def _seed_events():
	when = journal.utc_now().replace(microsecond=0, tzinfo=None)
	subject_id = "00000000-0000-4000-8000-000000000001"
	target_id = "00000000-0000-4000-8000-000000000002"
	journal.insert_row(journal.GENERATION, GENERATION, {
		"stream": "application", "generation_number": 2_000_000_001, "status": "Archived",
		"event_count": 2, "opened_at": when - timedelta(days=1), "sealed_at": when,
		"last_occurred_at": when, "archived_at": when,
	})
	application = make_event(
		"session.login", "denied", actor=USERS["auditor"], target_type="User", target_name=USERS["auditor"],
		occurred_at=when, request_id=REQUEST, session_id=SESSION, details={"method": "password"}, response_status=403,
		context={
			"subject_type": "user", "subject_id": subject_id, "target_kind": "document", "target_id": target_id,
			"auth_method": "password", "http_method": "POST", "route": "/api/method/{method}",
			"peer_ip": "192.0.2.1", "client_ip": "198.51.100.3", "destination_ip": "203.0.113.2",
			"trace_id": "0123456789abcdef0123456789abcdef", "gateway_request_id": "acceptance-workspace-gateway",
		},
	)
	application_next = make_event(
		"object.access", "success", actor=USERS["auditor"], target_type="User", target_name=USERS["auditor"],
		occurred_at=when + timedelta(seconds=1), request_id=REQUEST, session_id=SESSION, details={"operation": "read"},
	)
	administrative = make_event(
		"identity.role", "success", actor=USERS["policy"], target_type="User",
		target_name=USERS["auditor"], occurred_at=when, request_id=REQUEST, session_id=SESSION,
		details={"operation": "update"}, context={
			"subject_type": "user", "subject_id": "00000000-0000-4000-8000-000000000003",
			"target_kind": "document", "target_id": target_id,
			"trace_id": "fedcba9876543210fedcba9876543210", "gateway_request_id": "acceptance-workspace-admin-gateway",
		},
	)
	# Separate generations leave the site's active generation untouched.
	journal.insert_row(journal.GENERATION, ADMIN_GENERATION, {
		"stream": "administrative", "generation_number": 2_000_000_001, "status": "Archived",
		"event_count": 1, "opened_at": when - timedelta(days=1), "sealed_at": when,
		"last_occurred_at": when, "archived_at": when,
	})
	for event, generation, sequence in (
		(application, GENERATION, 1),
		(application_next, GENERATION, 2),
		(administrative, ADMIN_GENERATION, 1),
	):
		journal.accept(event)
		journal.publish(event, generation, sequence)
	return {
		"application": application.event_id,
		"related": application_next.event_id,
		"administrative": administrative.event_id,
		"generation": GENERATION,
		"session_id": SESSION,
		"request_id": REQUEST,
		"contexts": {"application": application.context, "administrative": administrative.context},
	}


def seed():
	_guard()
	cleanup()
	# The native list checks for Kanban boards when it builds its sidebar.
	_ensure_role(KANBAN_READER_ROLE)
	_grant_fixture_read("Kanban Board", role=KANBAN_READER_ROLE)
	completed_tours = frappe.as_json({name: {"is_complete": True} for name, _ in get_onboarding_ui_tours()})
	for key, user in USERS.items():
		_ensure_user(user, f"Audit Workspace {key.title()}", ["Desk User", *USER_ROLES[key]])
		preferences = {"onboarding_status": completed_tours}
		if key in {"russian", "policy_russian"}:
			preferences["language"] = "ru"
		elif key == "policy":
			preferences["language"] = "en"
		frappe.db.set_value("User", user, preferences)
		frappe.clear_cache(user=user)

	frappe.set_user(USERS["policy"])
	try:
		frappe.get_doc({"doctype": "Privacy Consent Policy", "policy_key": CONSENT_POLICY}).insert()
		source = frappe.get_doc({
			"doctype": "Personal Data Source", "source_title": CONSENT_SOURCE_TITLE, "source_doctype": "User",
			"relation_type": "User record", "enabled": 0, "allowed_fields": [{"source_field": "first_name"}],
		}).insert()
		frappe.get_doc({
			"doctype": "Privacy Resource", "resource_key": CONSENT_RESOURCE, "personal_data_source": source.name,
			"protect_native": 0, "website_route": f"/{CONSENT_RESOURCE}", "enabled": 1, "operation": "read",
		}).insert()
	finally:
		frappe.set_user("Administrator")

	lifecycle = _seed_events()
	when = journal.utc_now().replace(microsecond=0, tzinfo=None)
	journal.insert_row(SNAPSHOT, SNAPSHOT_ID, {
		"target_type": "Note", "target_name": SNAPSHOT_TITLE, "deleted_by": USERS["policy"],
		"document_created_at": when - timedelta(days=1), "deleted_at": when,
		"snapshot_json": json.dumps({"title": SNAPSHOT_TITLE}), "versions_json": "[]", "history_json": "{}",
	})
	frappe.get_doc({
		"doctype": "Prepared Report", "name": PREPARED,
		"report_name": workspace.REPORTS["application"], "status": "Completed",
	}).db_insert()
	frappe.db.commit()
	return {
		"users": USERS, "password": PASSWORD, "lifecycle": lifecycle,
		"custom_doctype": CUSTOM_DOCTYPE, "client_report": CLIENT_REPORT, "prepared_report": PREPARED,
		"snapshot_id": SNAPSHOT_ID, "snapshot_title": SNAPSHOT_TITLE,
		"consent_policy": CONSENT_POLICY,
		"new_consent_policy": CONSENT_POLICY_TO_CREATE, "consent_resource": CONSENT_RESOURCE,
	}


def revoke():
	_require_fixtures()
	user = frappe.get_doc("User", USERS["auditor_revoke"])
	user.roles = [row for row in user.roles if row.role != settings.AUDITOR_ROLE]
	user.save(ignore_permissions=True)
	frappe.db.commit()
	return {"revoked": True}


def customize():
	_require_fixtures()
	_cleanup_customization()
	if not frappe.db.exists("DocType", CUSTOM_DOCTYPE):
		frappe.get_doc({
			"doctype": "DocType", "name": CUSTOM_DOCTYPE, "module": "Dinext Common", "custom": 1,
			"fields": [{"fieldname": "title", "fieldtype": "Data", "label": "Title"}],
			"permissions": [{"role": settings.AUDITOR_ROLE, "read": 1, "report": 1}],
		}).insert(ignore_permissions=True)
	if not frappe.db.exists("Report", CLIENT_REPORT):
		frappe.get_doc({
			"doctype": "Report", "report_name": CLIENT_REPORT, "ref_doctype": CUSTOM_DOCTYPE,
			"report_type": "Report Builder", "is_standard": "No", "module": "Dinext Common",
			"roles": [{"role": settings.AUDITOR_ROLE}],
		}).insert(ignore_permissions=True)
	if not frappe.db.exists("Role Profile", ROLE_PROFILE):
		frappe.get_doc({
			"doctype": "Role Profile", "role_profile": ROLE_PROFILE,
			"roles": [{"role": settings.AUDITOR_ROLE}],
		}).insert(ignore_permissions=True)

	client = frappe.get_doc("User", USERS["client"])
	client.role_profile_name = ROLE_PROFILE
	client.save(ignore_permissions=True)
	for viewer in (USERS["auditor"], USERS["client"]):
		share.add_docshare("Report", CLIENT_REPORT, user=viewer, flags={"ignore_share_permission": True})

	_save_policy(lambda policy: policy.append("scope", {
		"target_kind": "DocType", "target_type": CUSTOM_DOCTYPE, "operation": "read",
	}))

	rows = layouts.changes(layouts.get_layout(workspace.WORKSPACE, layouts.PUBLIC))
	changes = _dashboard_changes()
	previous = {}
	for key, values in changes.items():
		updated = {**rows.get(key, {}), **values}
		previous[key] = [rows.get(key), updated]
		rows[key] = updated
	layouts.write(workspace.WORKSPACE, layouts.PUBLIC, rows)
	defaults.set_global_default(CATALOG_CHANGE, json.dumps(previous))
	frappe.db.commit()
	return _customization_state()


def _dashboard_changes():
	def report_key(stream):
		return card_id(workspace.WORKSPACE, {"element_type": "Report", "target": workspace.REPORTS[stream]})

	return {
		report_key("administrative"): {"disabled": True},
		report_key("application"): {"parent": "user-test-audit-section"},
		"user-test-audit-section": {"kind": "section", "title": PREFIX},
		"user-test-audit-report": {
			"kind": "navigation", "title": CLIENT_REPORT, "target": CLIENT_REPORT, "target_type": "Report",
			"roles": [settings.AUDITOR_ROLE], "parent": "user-test-audit-section",
		},
	}


def _customization_state():
	rows = layouts.changes(layouts.get_layout(workspace.WORKSPACE, layouts.PUBLIC))
	disabled, moved, section, report = [
		int(changes.items() <= rows.get(key, {}).items()) if "roles" not in changes else int(rows.get(key) == changes)
		for key, changes in _dashboard_changes().items()
	]
	return {
		"disabled_standard": disabled,
		"custom_section": moved * section,
		"client_report": report,
		"custom_doctype": len([row for row in settings.get_settings().scope if row.target_type == CUSTOM_DOCTYPE]),
		"role_profile": frappe.db.get_value("User", USERS["client"], "role_profile_name") == ROLE_PROFILE
		and settings.can("application", USERS["client"]),
	}


def migrate():
	_require_fixtures()
	from frappe.model.sync import sync_for
	from frappe.modules.utils import sync_customizations
	from frappe.utils.dashboard import sync_dashboards
	from frappe.utils.fixtures import sync_fixtures
	from frappe.utils.synchronization import filelock

	app = "dinext_common"
	with filelock("bench_migrate", timeout=1):
		frappe.flags.in_migrate = True
		frappe.flags.touched_tables = set()
		try:
			frappe.clear_cache()
			for method in frappe.get_hooks("before_migrate", app_name=app):
				frappe.get_attr(method)()
			sync_for(app)
			frappe.clear_cache()
			sync_fixtures(app)
			sync_dashboards(app)
			sync_customizations(app)
			for method in frappe.get_hooks("after_migrate", app_name=app):
				frappe.get_attr(method)()
			frappe.db.commit()
			frappe.clear_cache()
		finally:
			frappe.flags.in_migrate = False
			frappe.flags.pop("touched_tables", None)
	return _customization_state()
