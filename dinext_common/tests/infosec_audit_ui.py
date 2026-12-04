"""Fixtures for native audit endpoints on the local and CI benches."""

import frappe
from frappe import defaults
from frappe.core.doctype.user.user import generate_keys
from frappe.share import add_docshare

from dinext_common.infosec.events import validate_event_context

SETTINGS = "Information Security Settings"
STATE_KEY = "information_security_test_native_audit"
DOMAIN = "security-audit-test.invalid"


def _guard():
	if frappe.session.user != "Administrator" or frappe.local.site not in {"localhost", "ci.test"}:
		raise frappe.PermissionError("Native audit fixtures require the test administrator")


def _clear_config_cache():
	frappe.clear_document_cache(SETTINGS, SETTINGS)
	frappe.clear_cache(doctype=SETTINGS)


def _fixture_state():
	state = defaults.get_global_default(STATE_KEY)
	if not state:
		raise frappe.DoesNotExistError("Seed native audit fixtures first")
	return frappe.parse_json(state)


def _user(email, password, roles):
	user = frappe.get_doc({
		"doctype": "User",
		"email": email,
		"first_name": "Security Audit Fixture",
		"user_type": "System User",
		"language": "en",
		"enabled": 1,
		"send_welcome_email": 0,
		"new_password": password,
		"roles": [{"role": role} for role in roles],
	})
	user.insert(ignore_permissions=True)


def _save_policy(settings, actor):
	previous = frappe.session.user
	frappe.set_user(actor)
	try:
		current = frappe.get_single(SETTINGS)
		current.set("scope", [row.as_dict() for row in settings.scope])
		current.set("sources", [row.as_dict() for row in settings.sources])
		current.enabled = settings.enabled
		current.save(ignore_permissions=True)
	finally:
		frappe.set_user(previous)
	_clear_config_cache()


def seed():
	_guard()
	cleanup()
	settings = frappe.get_single(SETTINGS)
	tag = frappe.generate_hash(length=10)
	password = frappe.generate_hash(length=34)
	fixture = {
		"actor": f"{tag}.support@{DOMAIN}", "ordinary": f"{tag}.ordinary@{DOMAIN}",
		"provider": f"{tag}.provider@{DOMAIN}", "issue": None, "password": password,
	}
	state = {
		"users": [fixture["actor"], fixture["ordinary"], fixture["provider"], f"{tag}.policy@{DOMAIN}"],
		"enabled": settings.enabled,
		"issue": None,
		"source_id": "test-print-provider-" + tag,
	}
	state["policy"] = state["users"][-1]
	defaults.set_global_default(STATE_KEY, frappe.as_json(state))
	# The actor keeps a Desk session when the test revokes access to issues.
	_user(fixture["actor"], password, ["Desk User", "Support Team"])
	_user(fixture["ordinary"], password, [])
	_user(fixture["provider"], password, [])
	_user(state["policy"], password, ["Information Security Policy Manager"])
	fixture["actor_key"] = generate_keys(fixture["actor"])
	fixture["source_key"] = generate_keys(fixture["provider"])
	issue = frappe.get_doc({
		"doctype": "Issue", "subject": "Security audit test " + tag, "raised_by": fixture["actor"],
	}).insert(ignore_permissions=True).name
	add_docshare("Issue", issue, user=fixture["actor"], flags={"ignore_share_permission": True})
	fixture["source_id"] = state["source_id"]
	state["issue"] = fixture["issue"] = issue
	defaults.set_global_default(STATE_KEY, frappe.as_json(state))
	settings.append("scope", {"target_kind": "DocType", "target_type": "Issue", "target_name": issue, "operation": "read"})
	settings.append("sources", {
		"source_id": state["source_id"], "principal": fixture["provider"],
		"allowed_kinds": "output.printed\noutput.written", "workstation_id": "Test print host",
	})
	settings.enabled = 1
	_save_policy(settings, state["policy"])
	frappe.db.commit()
	return fixture


def results():
	_guard()

	state = _fixture_state()
	targets = [state["issue"], *state["users"]]
	fields = ["name", "kind", "outcome", "actor", "target_name", "session_id", "details", "schema_version",
		"investigation_context"]
	rows = {}
	for doctype in ("Application Audit Event", "Administrative Audit Event", "Audit Event Intake"):
		for row in frappe.get_all(doctype, filters={"target_name": ["in", targets]}, fields=fields):
			if isinstance(row.details, str):
				row.details = frappe.parse_json(row.details)
			raw_context = frappe.parse_json(row.pop("investigation_context"))
			row.context = validate_event_context(row.schema_version, raw_context)
			rows[row.name] = row
	return list(rows.values())


def revoke_support():
	_guard()
	state = _fixture_state()
	actor = state["users"][0]
	user = frappe.get_doc("User", actor)
	user.roles = [row for row in user.roles if row.role != "Support Team"]
	user.save(ignore_permissions=True)
	frappe.db.delete("DocShare", {"share_doctype": "Issue", "share_name": state["issue"], "user": actor})
	frappe.clear_cache(user=actor)
	frappe.db.commit()
	return True


def grant_support():
	_guard()
	state = _fixture_state()
	actor = state["users"][0]
	user = frappe.get_doc("User", actor)
	user.add_roles("Support Team")
	add_docshare("Issue", state["issue"], user=actor, flags={"ignore_share_permission": True})
	frappe.clear_cache(user=actor)
	frappe.db.commit()
	return True


def cleanup():
	_guard()
	raw_state = defaults.get_global_default(STATE_KEY)
	if not raw_state:
		return {"cleaned": True}
	state = frappe.parse_json(raw_state)
	users = state["users"]
	if any(not user.endswith("@" + DOMAIN) for user in users):
		raise frappe.ValidationError("The audit fixture state contains non-test users.")
	issue = state["issue"]
	if state.get("policy") and frappe.db.exists("User", state["policy"]):
		settings = frappe.get_single(SETTINGS)
		settings.set("scope", [row for row in settings.scope if not issue or row.target_name != issue])
		settings.set("sources", [row for row in settings.sources if row.source_id != state["source_id"]])
		settings.enabled = state["enabled"]
		_save_policy(settings, state["policy"])
	if issue and frappe.db.exists("Issue", issue):
		frappe.delete_doc("Issue", issue, ignore_permissions=True)
	from frappe.sessions import delete_session

	table = frappe.qb.DocType("Sessions")
	for user in users:
		for sid in frappe.qb.from_(table).select(table.sid).where(table.user == user).run(pluck=True):
			delete_session(sid=sid, user=user, reason="Test fixture cleanup")
		if frappe.db.exists("User", user):
			frappe.delete_doc("User", user, ignore_permissions=True)
	defaults.clear_default(key=STATE_KEY, parent="__default")
	frappe.db.commit()
	return {"cleaned": True}
