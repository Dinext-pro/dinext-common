"""Synthetic fixtures restricted to the isolated Workflow style test site."""

import frappe
from frappe.sessions import clear_sessions
from frappe.tests.ui_test_helpers import whitelist_for_tests

from dinext_common.tests.ui_test_helpers import (
	PASSWORD,
	_delete_tasks_for,
	_ensure_read_perm,
	_ensure_role,
	_ensure_user,
)

DOCTYPE = "Workflow Style Fixture"
USER = "cy.workflow.styles@example.invalid"
ROLE = "_Cypress Workflow Style Reviewer"
PREFIX = "_Workflow Style "
STYLES = ("Primary", "Info", "Success", "Warning", "Danger", "Inverse", "")


def _guard():
	if not frappe.conf.get("workflow_style_test_site"):
		raise frappe.PermissionError("Workflow style fixtures require the isolated test site")


def _master(doctype, name, **values):
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, "name": name, **values}).insert(ignore_permissions=True)


@whitelist_for_tests
def seed_workflow_styles():
	_guard()
	cleanup_workflow_styles()
	_ensure_role(ROLE)
	_ensure_read_perm("Kanban Board", ROLE)
	_ensure_user(USER, "Cypress Workflow Style Manager", [ROLE, "System Manager", "Desk User"])
	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": DOCTYPE,
			"module": "Custom",
			"custom": 1,
			"autoname": "hash",
			"title_field": "subject",
			"fields": [
				{"fieldname": "subject", "fieldtype": "Data", "label": "Subject", "in_list_view": 1},
				{"fieldname": "status", "fieldtype": "Data", "label": "Status", "in_list_view": 1},
				{"fieldname": "approver", "fieldtype": "Link", "label": "Approver", "options": "User"},
			],
			"permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1}],
		}
	).insert(ignore_permissions=True)
	start = PREFIX + "Start"
	_master("Workflow State", start, workflow_state_name=start, style="")
	transitions = []
	states = [{"state": start, "doc_status": "0", "allow_edit": "System Manager"}]
	for style in STYLES:
		name = PREFIX + (style or "Neutral")
		_master("Workflow State", name, workflow_state_name=name, style=style)
		action = (
			"Style approve"
			if style == "Success"
			else "Style reject"
			if style == "Danger"
			else "Style " + (style or "neutral")
		)
		_master(
			"Workflow Action Master",
			action,
			workflow_action_name=action,
			custom_icon="check" if style == "Success" else "close" if style == "Danger" else "",
		)
		states.append({"state": name, "doc_status": "0", "allow_edit": "System Manager"})
		transitions.append(
			{
				"state": start,
				"action": action,
				"next_state": name,
				"allowed": "System Manager",
				"allow_self_approval": 1,
				"custom_approver_source": "User Field",
				"custom_approver_field": "approver",
			}
		)
	frappe.get_doc(
		{
			"doctype": "Workflow",
			"workflow_name": PREFIX + "Main",
			"document_type": DOCTYPE,
			"workflow_state_field": "status",
			"is_active": 1,
			"send_email_alert": 0,
			"states": states,
			"transitions": transitions,
		}
	).insert(ignore_permissions=True)
	frappe.clear_cache(doctype=DOCTYPE)
	source = frappe.get_doc(
		{"doctype": DOCTYPE, "subject": "Workflow style example", "status": start, "approver": USER}
	).insert(ignore_permissions=True)
	task = frappe.db.get_value("Workflow Task", {
		"reference_doctype": DOCTYPE, "reference_name": source.name, "approver": USER, "status": "Working",
	})
	if not task:
		frappe.throw("Workflow style fixture did not open an approval task")
	result = {
		"doctype": DOCTYPE,
		"name": source.name,
		"task": task,
		"user": USER,
		"password": PASSWORD,
		"states": {style or "Neutral": PREFIX + (style or "Neutral") for style in STYLES},
	}
	return result


@whitelist_for_tests
def set_workflow_style(state, style):
	_guard()
	if not state.startswith(PREFIX) or style not in STYLES:
		raise frappe.PermissionError("Only owned fixture states may be changed")
	frappe.db.set_value("Workflow State", state, "style", style)
	frappe.clear_cache(doctype=DOCTYPE)


@whitelist_for_tests
def cleanup_workflow_styles():
	_guard()
	if frappe.db.exists("User", USER):
		clear_sessions(user=USER, force=True)
	if frappe.db.exists("DocType", DOCTYPE):
		names = frappe.get_all(DOCTYPE, pluck="name")
		_delete_tasks_for(DOCTYPE, names)
		for doctype in ("Workflow Document Context", "Workflow Process"):
			frappe.db.delete(doctype, {"reference_doctype": DOCTYPE})
		for name in names:
			frappe.delete_doc(DOCTYPE, name, force=True, ignore_permissions=True)
	for name in frappe.get_all("Workflow", filters={"document_type": DOCTYPE}, pluck="name"):
		frappe.delete_doc("Workflow", name, force=True, ignore_permissions=True)
	if frappe.db.exists("DocType", DOCTYPE):
		frappe.delete_doc("DocType", DOCTYPE, force=True, ignore_permissions=True)
	if frappe.db.exists("User", USER):
		frappe.delete_doc("User", USER, force=True, ignore_permissions=True)
	frappe.db.delete("Custom DocPerm", {"role": ROLE})
	if frappe.db.exists("Role", ROLE):
		frappe.delete_doc("Role", ROLE, force=True, ignore_permissions=True)
	for doctype, pattern in (("Workflow State", PREFIX + "%"), ("Workflow Action Master", "Style %")):
		for name in frappe.get_all(doctype, filters={"name": ["like", pattern]}, pluck="name"):
			frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
	frappe.clear_cache()
	return {"cleaned": True}
