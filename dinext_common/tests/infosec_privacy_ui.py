"""Synthetic fixtures for cross-channel privacy acceptance on the local and CI sites."""

import json
from uuid import uuid4

import frappe
from frappe import defaults
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils.background_jobs import get_job

from dinext_common.infosec.personal_data import _reminder_owner
from dinext_common.infosec.privacy_access import invalidate_resources
from dinext_common.infosec.privacy_consent import subject_reference
from dinext_common.infosec.privacy_export import REQUEST, generate
from dinext_common.infosec.settings import SETTINGS

STATE = "dinext_infosec_privacy_ui_fixture"
_FLAGS = ("enabled", "enable_privacy_controls", "enable_subject_exports")
_POLICY = "Information Security Policy Manager"


def _guard():
	if frappe.session.user != "Administrator" or frappe.local.site not in {"localhost", "ci.test"}:
		raise frappe.PermissionError("Privacy fixtures require the local test administrator.")


def _user(email, password, roles, *, desk=True, language="en"):
	return frappe.get_doc({
		"doctype": "User", "email": email, "first_name": "Synthetic privacy",
		"last_name": "Fixture", "enabled": 1, "send_welcome_email": 0, "language": language,
		"user_type": "System User" if desk else "Website User", "new_password": password,
		"roles": [{"role": role} for role in roles],
	}).insert(ignore_permissions=True)


def _settings(flags, manager):
	previous = frappe.session.user
	frappe.set_user(manager)
	try:
		policy = frappe.get_single(SETTINGS)
		policy.update(flags)
		policy.save()
	finally:
		frappe.set_user(previous)


def _insert(doctype, **fields):
	return frappe.get_doc({"doctype": doctype, **fields}).insert()


def seed():
	_guard()
	cleanup()
	tag = uuid4().hex[:8]
	customer_type = f"Privacy Fixture {tag}"
	roles = [f"Privacy Audience {tag} {index}" for index in range(2)] + [f"Privacy Desk {tag}"]
	users = {role: f"{tag}.{role}@privacy-test.invalid"
		for role in ("subject", "desk", "desk_peer", "other", "manager", "auditor", "exporter")}
	settings = frappe.get_single(SETTINGS)
	state = {
		"users": users, "roles": roles, "doctype": customer_type, "tag": tag,
		"saved": {field: settings.get(field) for field in _FLAGS}, "profiles": [],
	}
	defaults.set_global_default(STATE, frappe.as_json(state))
	frappe.db.commit()
	try:
		return _seed(state)
	except Exception:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		cleanup()
		raise


def _seed(state):
	from urllib.parse import quote

	users, roles, customer_type, tag = (state[key] for key in ("users", "roles", "doctype", "tag"))
	password = "P!" + uuid4().hex + "#v7"
	for role in roles:
		_insert("Role", role_name=role, desk_access=int(role == roles[2]))
	_user(users["manager"], password, [_POLICY, "System Manager"])
	_user(users["auditor"], password, ["Information Security Auditor"])
	_user(users["exporter"], password, ["Information Security Auditor", "Information Security Audit Exporter"])
	_user(users["subject"], password, roles[:2], desk=False)
	_user(users["desk"], password, roles)
	_user(users["desk_peer"], password, [roles[0], roles[2]], language="ru")
	_user(users["other"], password, [], desk=False)
	_insert("DocType", name=customer_type, module="Dinext Common", custom=1, autoname="hash", fields=[
		{"fieldname": "subject_user", "label": "Subject", "fieldtype": "Link", "options": "User", "reqd": 1},
		{"fieldname": "private_note", "label": "Private Note", "fieldtype": "Data"},
	], permissions=[{"role": roles[1], "read": 1}])
	create_custom_fields({customer_type: [{
		"fieldname": "custom_department", "label": "Department", "fieldtype": "Data", "insert_after": "subject_user",
	}]})
	own = _insert(customer_type, subject_user=users["subject"], custom_department="Research", private_note="omit A")
	_insert(customer_type, subject_user=users["subject"], custom_department="Design", private_note="omit B")
	_insert(customer_type, subject_user=users["desk"], custom_department="Desk assignment", private_note="omit D")
	foreign = _insert(customer_type, subject_user=users["other"], custom_department="Other subject", private_note="omit C")
	frappe.set_user(users["manager"])
	for index, (doctype, relation, link, allowed, route) in enumerate((
		("User", "User record", None, "full_name", "/me"),
		(customer_type, "Direct User link", "subject_user", "custom_department", None),
	)):
		source = _insert("Personal Data Source", source_title=f"Privacy source {tag} {index}",
			source_doctype=doctype, relation_type=relation, link_field=link, enabled=1, allow_self_service=1,
			allowed_fields=[{"source_field": allowed}])
		resource = _insert("Privacy Resource", resource_key=f"privacy-{tag}-{index}", personal_data_source=source.name,
			website_route=route, protect_native=not route, enabled=1, operation="read")
		policy = _insert("Privacy Consent Policy", policy_key=resource.name)
		version = _insert("Privacy Consent Version", policy=policy.name, purpose=f"Synthetic consent {index}",
			terms=f"Synthetic terms {tag} {index}", audience=[{"role": roles[index]}],
			resources=[{"resource": resource.name}]).submit()
		state["profiles"].append({
			"source": source.name, "resource": resource.name, "policy": policy.name, "version": version.name,
			"path": route or f"/api/resource/{quote(customer_type, safe='')}/{quote(own.name, safe='')}",
			"foreign_path": None if route else f"/api/resource/{quote(customer_type, safe='')}/{quote(foreign.name, safe='')}",
		})
		frappe.set_user("Administrator")
		defaults.set_global_default(STATE, frappe.as_json(state))
		frappe.set_user(users["manager"])
	frappe.set_user("Administrator")
	_settings({field: 1 for field in _FLAGS}, users["manager"])
	frappe.db.commit()
	invalidate_resources()
	return {"users": users, "password": password, "profiles": state["profiles"], "source_doctype": customer_type}


def set_features(controls, exports):
	_guard()
	state = json.loads(defaults.get_global_default(STATE))
	_settings({"enable_privacy_controls": int(controls), "enable_subject_exports": int(exports)}, state["users"]["manager"])
	return True


def revise_consent(policy):
	_guard()
	state = json.loads(defaults.get_global_default(STATE))
	if policy not in {profile["policy"] for profile in state["profiles"]}:
		raise frappe.PermissionError
	frappe.set_user(state["users"]["manager"])
	try:
		current = frappe.db.get_value("Privacy Consent Policy", policy, "active_version")
		previous = frappe.get_doc("Privacy Consent Version", current)
		return _insert(
			"Privacy Consent Version", policy=policy, purpose=previous.purpose,
			terms=f"Revised terms\n{previous.terms}", audience=[{"role": row.role} for row in previous.audience],
			resources=[{"resource": row.resource} for row in previous.resources],
		).submit().name
	finally:
		frappe.set_user("Administrator")


def generate_request(request_name):
	_guard()
	state = json.loads(defaults.get_global_default(STATE))
	user = frappe.db.get_value(REQUEST, request_name, "user")
	if user not in {state["users"]["subject"], state["users"]["desk"]}:
		raise frappe.PermissionError
	frappe.set_user(user)
	try:
		generate(request_name)
	finally:
		frappe.set_user("Administrator")
	return True


def access_events():
	_guard()
	state = json.loads(defaults.get_global_default(STATE))
	filters = {
		"kind": "privacy.access", "target_name": ["in", [row["resource"] for row in state["profiles"]]],
		"actor": ["in", list(state["users"].values())],
	}
	result = {}
	for table in ("Audit Event Intake", "Application Audit Event"):
		for row in frappe.get_all(table, filters=filters,
			fields=["name", "target_name", "outcome", "actor", "details", "request_id"]):
			if row.details:
				row.details = frappe.parse_json(row.details)
				result[row.name] = row
	return list(result.values())


def role_assignment_race():
	from concurrent.futures import ThreadPoolExecutor
	from threading import Barrier

	_guard()
	state = json.loads(defaults.get_global_default(STATE))
	subject = state["users"]["subject"]
	manager = state["users"]["manager"]
	first, second = state["roles"][0], f"Privacy Conflict {state['tag']}"
	site, sites_path = frappe.local.site, frappe.local.sites_path
	_insert("Role", role_name=second, desk_access=0)
	frappe.db.commit()
	barrier = Barrier(2, timeout=30)

	def write(is_policy):
		frappe.init(site, sites_path=sites_path)
		frappe.connect()
		frappe.set_user(manager if is_policy else "Administrator")
		try:
			doc = frappe.get_single(SETTINGS) if is_policy else frappe.get_doc("User", subject)
			if is_policy:
				doc.append("incompatible_roles", {"first_role": first, "second_role": second})
			else:
				doc.append_roles(second)
			barrier.wait()
			doc.save()
			frappe.db.commit()
			return True
		except frappe.ValidationError:
			frappe.db.rollback()
			return False
		finally:
			frappe.destroy()

	try:
		with ThreadPoolExecutor(max_workers=2) as workers:
			assigned, policy = workers.map(write, (False, True))
		pair_exists = any(row.second_role == second for row in frappe.get_single(SETTINGS).incompatible_roles)
		role_exists = second in {row.role for row in frappe.get_doc("User", subject).roles}
		assert assigned != policy and pair_exists == policy and role_exists == assigned
		return True
	finally:
		frappe.db.rollback()
		frappe.set_user(manager)
		settings = frappe.get_single(SETTINGS)
		if any(row.second_role == second for row in settings.incompatible_roles):
			settings.set("incompatible_roles", [row for row in settings.incompatible_roles if row.second_role != second])
			settings.save()
		frappe.set_user("Administrator")
		user = frappe.get_doc("User", subject)
		if any(row.role == second for row in user.roles):
			user.remove_roles(second)
		frappe.delete_doc("Role", second, ignore_permissions=True, force=True)
		frappe.db.commit()


def cleanup():
	_guard()
	raw = defaults.get_global_default(STATE)
	if not raw:
		return True
	state = json.loads(raw)
	users = state["users"]
	if frappe.db.exists("User", users["manager"]):
		_settings(state["saved"], users["manager"])
	for role in ("desk", "desk_peer"):
		if (email := users.get(role)) and frappe.db.exists("User", email):
			defaults.clear_default(parent=_reminder_owner(subject_reference(email)))
	for profile in reversed(state["profiles"]):
		frappe.db.delete("Privacy Consent Decision", {"policy": profile["policy"]})
		versions = frappe.get_all("Privacy Consent Version", {"policy": profile["policy"]}, pluck="name")
		if versions:
			frappe.db.delete("Privacy Consent Role", {"parent": ["in", versions]})
			frappe.db.delete("Privacy Consent Resource", {"parent": ["in", versions]})
			frappe.db.delete("Privacy Consent Version", {"policy": profile["policy"]})
		frappe.db.delete("Privacy Consent Policy", {"name": profile["policy"]})
		frappe.db.delete("Privacy Resource", {"name": profile["resource"]})
		frappe.db.delete("Personal Data Source Field", {"parent": profile["source"]})
		frappe.db.delete("Personal Data Source", {"name": profile["source"]})

	for request_name in frappe.get_all(REQUEST, {"user": ["in", list(users.values())]}, pluck="name"):
		if job := get_job(request_name):
			job.delete()
		for file_name in frappe.get_all("File", {
			"attached_to_doctype": REQUEST, "attached_to_name": request_name,
		}, pluck="name"):
			file = frappe.get_doc("File", file_name)
			file.delete_file_from_filesystem()
			frappe.db.delete("File", {"name": file_name})
		frappe.db.delete(REQUEST, {"name": request_name})

	doctype = state["doctype"]
	if frappe.db.exists("DocType", doctype):
		frappe.delete_doc("DocType", doctype, ignore_permissions=True, force=True)
	for email in users.values():
		frappe.db.delete("Sessions", {"user": email})
		frappe.db.delete("Has Role", {"parent": email, "parenttype": "User"})
		frappe.db.delete("User", {"name": email})
		frappe.db.sql("DELETE FROM `__Auth` WHERE doctype = %s AND name = %s", ("User", email))
		frappe.clear_cache(user=email)
	for role in state["roles"]:
		if frappe.db.exists("Role", role):
			frappe.delete_doc("Role", role, ignore_permissions=True, force=True)
	defaults.clear_default(STATE, parent="__default")
	frappe.db.commit()
	invalidate_resources()
	return True
