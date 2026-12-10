"""Disposable records for multiple active Workflow schemas on an isolated local site."""

from __future__ import annotations

import frappe
from frappe.sessions import clear_sessions
from frappe.tests.ui_test_helpers import whitelist_for_tests
from frappe.utils import add_to_date

from dinext_common.tests.ui_test_helpers import (
	PASSWORD,
	_delete_tasks_for,
	_engine_paused,
	_ensure_master,
	_ensure_read_perm,
	_ensure_role,
	_ensure_user,
)

PREFIX = "_Cypress Scenario"
SOURCE = "Cypress Scenario Source"
ORDINARY_SOURCE = "Cypress Ordinary Source"
NATIVE_WORKFLOW = PREFIX + " Frappe Native"
GROUP = "Cypress Approval Group"
USER = "cy.workflow.scenarios@example.com"
RUSSIAN_USER = "cy.workflow.scenarios.ru@example.com"
DIAGRAM_READER = "cy.workflow.scenarios.diagram@example.com"
DESIGNER_USER = "cy.workflow.scenarios.designer@example.com"
PROGRESS_USER = "cy.workflow.scenarios.progress@example.com"
ROLE = PREFIX + " Approver"
MONITOR = PREFIX + " Monitor"
EMPTY_ROLE = PREFIX + " Empty Reviewer Role"
EDITOR = PREFIX + " Editor A"
OTHER_EDITOR = PREFIX + " Editor B"
DESIGNER = PREFIX + " Designer"
ESCALATE = PREFIX + " Escalate"
EDGE_ROLE_TRANSLATION = PREFIX + " Edge Role Translation"
CACHE = "workflow_scenario_ui_previous"
FIELDS = ("scenario_state_a", "scenario_state_b")
STATES = ("Scenario Waiting A", "Scenario Done A", "Scenario Waiting B", "Scenario Done B")


def _guard():
	frappe.only_for("System Manager")
	if not (getattr(frappe.local, "dev_server", False) and frappe.conf.get("workflow_scenarios_test_site")):
		raise frappe.PermissionError("Workflow scenario fixtures require an isolated development test site")


@whitelist_for_tests(methods=["POST"])
def cleanup():
	_guard()
	names = frappe.get_all(SOURCE, pluck="name") if frappe.db.exists("DocType", SOURCE) else []
	with _engine_paused():
		_delete_tasks_for(SOURCE, names)
		if names:
			frappe.db.delete("Error Log", {"reference_doctype": SOURCE, "reference_name": ("in", names)})
		for doctype in ("Workflow Document Context", "Workflow Process"):
			if names:
				frappe.db.delete(doctype, {"reference_doctype": SOURCE, "reference_name": ("in", names)})
		for name in names:
			frappe.delete_doc(SOURCE, name, force=True, ignore_permissions=True)
	for suffix in (" A", " B", " Optional", " Merge", " Policies", " Frappe Native"):
			if frappe.db.exists("Workflow", PREFIX + suffix):
				frappe.delete_doc("Workflow", PREFIX + suffix, force=True, ignore_permissions=True)
	if frappe.db.exists("Workflow Action Master", ESCALATE):
		frappe.delete_doc("Workflow Action Master", ESCALATE, force=True, ignore_permissions=True)
	if frappe.db.exists("Translation", EDGE_ROLE_TRANSLATION):
		frappe.delete_doc("Translation", EDGE_ROLE_TRANSLATION, ignore_permissions=True)
	if frappe.db.exists("User Group", GROUP):
		frappe.delete_doc("User Group", GROUP, force=True, ignore_permissions=True)
	if frappe.db.exists("DocType", ORDINARY_SOURCE):
		frappe.db.delete("Workflow Action", {"reference_doctype": ORDINARY_SOURCE})
		for name in frappe.get_all(ORDINARY_SOURCE, pluck="name"):
			frappe.delete_doc(ORDINARY_SOURCE, name, force=True, ignore_permissions=True)
		frappe.delete_doc("DocType", ORDINARY_SOURCE, force=True, ignore_permissions=True)
	for doctype in ("Workflow Document Context", "Workflow Process"):
		frappe.db.delete(doctype, {"reference_doctype": ORDINARY_SOURCE})
	for name in frappe.cache.get_value(CACHE) or []:
		if frappe.db.exists("Workflow", name):
			frappe.db.set_value("Workflow", name, "is_active", 1, update_modified=False)
	frappe.cache.delete_value(CACHE)
	for user in (USER, RUSSIAN_USER, DESIGNER_USER, DIAGRAM_READER):
		if frappe.db.exists("User", user):
			clear_sessions(user=user, force=True)
			frappe.delete_doc("User", user, force=True, ignore_permissions=True)
	for role in (ROLE, MONITOR, EDITOR, OTHER_EDITOR, DESIGNER, EMPTY_ROLE):
		for doctype in ("Custom DocPerm", "DocType Permission Condition"):
			frappe.db.delete(doctype, {"role": role})
		if frappe.db.exists("Role", role):
			frappe.delete_doc("Role", role, force=True, ignore_permissions=True)
	if frappe.db.exists("DocType", SOURCE):
		frappe.delete_doc("DocType", SOURCE, force=True, ignore_permissions=True)
	for state in STATES:
		if frappe.db.exists("Workflow State", state):
			frappe.delete_doc("Workflow State", state, force=True, ignore_permissions=True)
	frappe.clear_cache()
	return {"cleaned": True}


@whitelist_for_tests(methods=["POST"])
def seed(with_documents: bool = True):
	_guard()
	cleanup()
	for role in (ROLE, MONITOR, EDITOR, OTHER_EDITOR, DESIGNER):
		_ensure_role(role)
	_ensure_user(USER, "Scenario Reviewer", [ROLE, EDITOR, MONITOR, "Desk User"])
	_ensure_user(RUSSIAN_USER, "Scenario Reviewer RU", [ROLE, EDITOR, MONITOR, "Desk User"])
	_ensure_user(DIAGRAM_READER, "Scenario Diagram Reader", [EDITOR, "Desk User"])
	frappe.db.set_value("User", RUSSIAN_USER, "language", "ru", update_modified=False)
	_ensure_user(DESIGNER_USER, "Scenario Designer", [DESIGNER, "System Manager", "Desk User"])
	frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Workflow", "parenttype": "DocType",
		"parentfield": "permissions", "role": DESIGNER, "permlevel": 0, "read": 1, "write": 1, "create": 1}).insert(ignore_permissions=True)
	for doctype in ("Report", "Kanban Board", "Workflow Task"):
		_ensure_read_perm(doctype, ROLE)
	for doctype in ("Report", "Kanban Board"):
		_ensure_read_perm(doctype, EDITOR)
		_ensure_read_perm(doctype, DESIGNER)
	frappe.get_doc({"doctype": "DocType", "name": SOURCE, "module": "Dinext Common", "custom": 1,
		"autoname": "hash", "title_field": "title", "track_changes": 0,
		"fields": [{"fieldname": "title", "label": "Title", "fieldtype": "Data", "reqd": 1, "in_list_view": 1},
			{"fieldname": "status", "label": "Status", "fieldtype": "Data", "default": "Open"},
			*({"fieldname": field, "label": field, "fieldtype": "Link", "options": "Workflow State", "read_only": 1}
				for field in FIELDS)],
		"permissions": [
			{"role": ROLE, "read": 1},
			{"role": EDITOR, "read": 1, "write": 1},
			{"role": DESIGNER, "read": 1},
		],
	}).insert(ignore_permissions=True)
	active = frappe.get_all("Workflow", filters={"document_type": SOURCE, "is_active": 1}, pluck="name")
	frappe.cache.set_value(CACHE, active)
	for name in active:
		frappe.db.set_value("Workflow", name, "is_active", 0, update_modified=False)
	for state in STATES:
		_ensure_master("Workflow State", state, {"workflow_state_name": state,
			"style": "Warning" if "Waiting" in state else "Success"})
	_ensure_master("Workflow Action Master", "Approve", {"workflow_action_name": "Approve"})
	for index, suffix in enumerate(("A", "B")):
		field, start, end = FIELDS[index], STATES[index * 2], STATES[index * 2 + 1]
		orders = frappe.get_all("Workflow", filters={"document_type": SOURCE}, pluck="custom_selection_order")
		order = max((int(value or 0) for value in orders), default=0) + 1
		condition = f'doc.title.startswith("{PREFIX} {suffix}") and (doc.get("{field}") != "{end}" or doc.title.endswith("Repeat"))'
		frappe.get_doc({"doctype": "Workflow", "workflow_name": PREFIX + " " + suffix,
			"document_type": SOURCE, "workflow_state_field": field, "is_active": 1,
			"override_status": 0, "send_email_alert": 0, "custom_activation_condition": condition,
			"custom_selection_order": order,
			"custom_approval_monitor_roles": [{"role": MONITOR}] if index == 0 else [],
			"states": [{"state": start, "doc_status": "0", "allow_edit": EDITOR if index == 0 else OTHER_EDITOR},
				{"state": end, "doc_status": "0", "allow_edit": EDITOR if index == 0 else OTHER_EDITOR}],
			"transitions": [{"state": start, "action": "Approve", "next_state": end,
				"allowed": ROLE, "allow_self_approval": 1, "custom_parallel_approval_policy": "Any",
				"custom_transition_uuid": "cypress-scenario-" + suffix.lower(), "custom_comment_is_required": index}],
		}).insert(ignore_permissions=True)
	frappe.clear_cache()
	docs = {}
	if with_documents:
		for suffix, purpose in (("A", "Form"), ("B", "Form"), ("A", "List"), ("B", "List"), ("A", "Repeat")):
			doc = frappe.get_doc({"doctype": SOURCE, "title": f"{PREFIX} {suffix} {purpose}", "status": "Open"})
			doc.insert(ignore_permissions=True)
			docs[suffix.lower() + "_" + purpose.lower()] = doc.name
	return {"user": USER, "russian_user": RUSSIAN_USER, "designer": DESIGNER_USER, "diagram_reader": DIAGRAM_READER,
		"password": PASSWORD, "doctype": SOURCE, "documents": docs, "state_fields": FIELDS,
		"workflows": [PREFIX + " A", PREFIX + " B"], "uuids": ["cypress-scenario-a", "cypress-scenario-b"]}


@whitelist_for_tests(methods=["POST"])
def seed_configuration():
	_guard()
	fixture = seed(with_documents=False)
	_ensure_read_perm("User Group", DESIGNER)
	_ensure_master("Workflow Action Master", ESCALATE, {"workflow_action_name": ESCALATE})
	workflow = frappe.get_doc("Workflow", fixture["workflows"][0])
	workflow.append("transitions", {
		"state": STATES[0], "next_state": STATES[1], "action": ESCALATE,
		"allowed": ROLE, "allow_self_approval": 1, "custom_parallel_approval_policy": "Any",
	})
	workflow.save(ignore_permissions=True)
	frappe.get_doc({
		"doctype": "User Group",
		"user_group_members": [{"user": USER}, {"user": DIAGRAM_READER}],
	}).insert(ignore_permissions=True, set_name=GROUP)
	frappe.db.set_value("User", DESIGNER_USER, "language", "ru", update_modified=False)
	frappe.clear_cache()
	return {**fixture, "group": GROUP, "alternative": ESCALATE}


@whitelist_for_tests(methods=["POST"])
def seed_configuration_source(label: str):
	_guard()
	if label not in {"Group eligibility", "Strict quorum", "Eligibility changed"}:
		frappe.throw("Unsupported Cypress fixture")
	doc = frappe.get_doc(doctype=SOURCE, title=f"{PREFIX} A {label}").insert(ignore_permissions=True)
	return {"name": doc.name}


@whitelist_for_tests(methods=["POST"])
def seed_ordinary_source():
	_guard()
	if not frappe.db.exists("DocType", ORDINARY_SOURCE):
		frappe.get_doc({
			"doctype": "DocType", "name": ORDINARY_SOURCE, "module": "Dinext Common", "custom": 1,
			"autoname": "hash", "title_field": "title", "track_changes": 0,
			"fields": [
				{"fieldname": "title", "label": "Title", "fieldtype": "Data", "in_list_view": 1},
				{"fieldname": "native_workflow_state", "label": "Workflow State",
				 "fieldtype": "Link", "options": "Workflow State", "read_only": 1},
			],
			"permissions": [{"role": EDITOR, "read": 1, "write": 1, "delete": 1}],
		}).insert(ignore_permissions=True)
	doc = frappe.get_doc(doctype=ORDINARY_SOURCE, title="Cypress document without a Workflow").insert(ignore_permissions=True)
	return {"name": doc.name, "doctype": doc.doctype}


@whitelist_for_tests(methods=["POST"])
def seed_native_workflow():
	_guard()
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled

	if is_engine_enabled():
		frappe.throw("The native Workflow fixture requires explicit site opt-out")
	cleanup()
	_ensure_role(EDITOR)
	_ensure_user(USER, "Scenario Reviewer", [EDITOR, "Desk User"])
	for doctype in ("Kanban Board", "Report", "Workflow"):
		_ensure_read_perm(doctype, EDITOR)
	source = seed_ordinary_source()
	start, end = STATES[:2]
	for state in (start, end):
		_ensure_master("Workflow State", state, {"workflow_state_name": state})
	_ensure_master("Workflow Action Master", "Approve", {"workflow_action_name": "Approve"})
	frappe.get_doc({
		"doctype": "Workflow", "workflow_name": NATIVE_WORKFLOW, "document_type": ORDINARY_SOURCE,
		"workflow_state_field": "native_workflow_state", "send_email_alert": 0, "is_active": 1,
		"states": [{"state": state, "doc_status": "0", "allow_edit": EDITOR} for state in (start, end)],
		"transitions": [{"state": start, "next_state": end, "action": "Approve",
		                 "allowed": EDITOR, "allow_self_approval": 1}],
	}).insert(ignore_permissions=True)
	frappe.db.set_value(
		ORDINARY_SOURCE, source["name"],
		{"title": "Cypress document using native Workflow", "native_workflow_state": start},
		update_modified=False,
	)
	frappe.clear_cache()
	return {**source, "workflow": NATIVE_WORKFLOW, "user": USER, "password": PASSWORD, "start": start, "end": end}


@whitelist_for_tests(methods=["POST"])
def seed_optional_diagram():
	_guard()
	name = PREFIX + " Optional"
	start, skipped, review, done = STATES
	_ensure_master("Workflow Action Master", "Reject", {"workflow_action_name": "Reject"})
	frappe.get_doc({
		"doctype": "Workflow", "workflow_name": name, "document_type": SOURCE,
		"workflow_state_field": FIELDS[0], "is_active": 1, "custom_selection_order": 3,
		"override_status": 0, "send_email_alert": 0, "custom_activation_condition": f"doc.title == {name!r}",
		"custom_approval_monitor_roles": [{"role": MONITOR}],
		"states": [
			{"state": state, "doc_status": "0", "allow_edit": EDITOR, "is_optional_state": int(state in (start, skipped))}
			for state in (start, review, done, skipped)
		],
		"transitions": [
			{"state": previous, "next_state": following, "action": action, "allowed": ROLE,
			 "allow_self_approval": 1, "custom_parallel_approval_policy": "Any"}
			for previous, following, action in (
				(start, review, "Approve"), (review, done, "Approve"), (review, skipped, "Reject"),
			)
		],
	}).insert(ignore_permissions=True)
	doc = frappe.get_doc({"doctype": SOURCE, "title": name}).insert(ignore_permissions=True)
	return {"name": doc.name, "start": start, "review": review, "skipped": skipped}


@whitelist_for_tests(methods=["POST"])
def seed_diagram_history():
	_guard()
	from dinext_common.workflow_approval.scenarios.service import get_context

	doc = frappe.get_doc(doctype=SOURCE, title=f"{PREFIX} A History").insert(ignore_permissions=True)
	context = get_context(doc)
	active_task = frappe.db.get_value(
		"Workflow Task", {
			"workflow_process": context["process_id"], "status": "Working", "approver": RUSSIAN_USER,
		}, ["name", "creation"], as_dict=True,
	)
	assert active_task, "The synthetic workflow needs a current approval round"
	current_comment = "Current decision <b>stay in review</b>\nSecond line"
	frappe.db.set_value("Workflow Task", active_task.name, {
		"status": "Completed", "action": "Approve", "next_state": STATES[1],
		"completed_at": active_task.creation, "vote_comment": current_comment,
	})
	for index in range(1, 28):
		opened = add_to_date(active_task.creation, seconds=-index, as_datetime=True)
		task = frappe.get_doc(
			doctype="Workflow Task", doc=SOURCE, wt_docname=doc.name,
			reference_doctype=SOURCE, reference_name=doc.name, source_created_at=doc.creation,
			workflow=context["workflow"], workflow_process=context["process_id"], workflow_state=context["state"],
			approval_round_id=frappe.generate_hash(length=24), approver=USER, action="Approve", next_state=STATES[1],
			status="Completed", round_status="Transitioned", completed_at=opened,
			vote_comment=f"Diagram history vote {index}",
		).insert(ignore_permissions=True, set_name=frappe.generate_hash(length=24))
		frappe.db.set_value("Workflow Task", task.name, "creation", opened, update_modified=False)
	return {"name": doc.name, "current_comment": current_comment}


@whitelist_for_tests(methods=["POST"])
def seed_converging_diagram():
	_guard()
	name = PREFIX + " Merge"
	start, approved, escalation, alternative = STATES
	for action in (ESCALATE, "Reject"):
		_ensure_master("Workflow Action Master", action, {"workflow_action_name": action})
	frappe.get_doc({
		"doctype": "Workflow", "workflow_name": name, "document_type": SOURCE,
		"workflow_state_field": FIELDS[0], "is_active": 1, "custom_selection_order": 4,
		"override_status": 0, "send_email_alert": 0, "custom_activation_condition": f"doc.title == {name!r}",
		"states": [{"state": state, "doc_status": "0", "allow_edit": EDITOR} for state in STATES],
		"transitions": [
			{"state": previous, "next_state": following, "action": action, "allowed": ROLE,
			 "allow_self_approval": 1, "custom_parallel_approval_policy": "Any"}
			for previous, following, action in (
				(start, approved, "Approve"), (start, escalation, ESCALATE), (start, alternative, "Reject"),
				(escalation, approved, "Approve"), (approved, start, "Reject"),
			)
		],
	}).insert(ignore_permissions=True)
	doc = frappe.get_doc(doctype=SOURCE, title=name).insert(ignore_permissions=True)
	return {"name": doc.name, "start": start, "approved": approved, "escalation": escalation, "alternative": alternative}


@whitelist_for_tests(methods=["POST"])
def seed_diagram_edge_policies():
	_guard()
	from dinext_common.workflow_approval.scenarios.metadata import next_selection_order

	name = PREFIX + " Policies"
	start, review, approved = STATES[:3]
	roles = {"All": ROLE, "Any": EDITOR, "Minimum": MONITOR}
	if not frappe.db.exists("Workflow", name):
		rules = [(start, review, policy, role) for policy, role in roles.items()]
		rules.extend([(start, approved, "Any", ROLE), (review, approved, "Any", ROLE)])
		frappe.get_doc({
			"doctype": "Workflow", "workflow_name": name, "document_type": SOURCE,
			"workflow_state_field": FIELDS[0], "is_active": 1, "custom_selection_order": next_selection_order(SOURCE),
			"override_status": 0, "send_email_alert": 0, "custom_activation_condition": f"doc.title == {name!r}",
			"custom_approval_monitor_roles": [{"role": MONITOR}],
			"states": [{"state": state, "doc_status": "0", "allow_edit": EDITOR} for state in (start, review, approved)],
			"transitions": [
				{"state": previous, "next_state": next_state, "action": "Approve", "allowed": role,
				 "allow_self_approval": 1, "custom_parallel_approval_policy": policy,
				 "custom_minimum_approvals": 2 if policy == "Minimum" else 0}
				for previous, next_state, policy, role in rules
			],
		}).insert(ignore_permissions=True)
	translated_role = "Проверяющий на схеме"
	if not frappe.db.exists("Translation", EDGE_ROLE_TRANSLATION):
		frappe.get_doc(doctype="Translation", language="ru", source_text=MONITOR, translated_text=translated_role).insert(
			ignore_permissions=True, set_name=EDGE_ROLE_TRANSLATION,
		)
	doc = frappe.get_doc(doctype=SOURCE, title=name).insert(ignore_permissions=True)
	return {
		"name": doc.name, "roles": roles, "translated_role": translated_role,
		"start": start, "review": review, "approved": approved,
	}


@whitelist_for_tests(methods=["POST"])
def seed_progress_user():
	_guard()
	_ensure_user(PROGRESS_USER, "Scenario Progress Reviewer", ["System Manager", "Desk User"])
	return {"user": PROGRESS_USER, "password": PASSWORD}


@whitelist_for_tests(methods=["POST"])
def cleanup_progress_user():
	_guard()
	if frappe.db.exists("User", PROGRESS_USER):
		clear_sessions(user=PROGRESS_USER, force=True)
		frappe.delete_doc("User", PROGRESS_USER, force=True, ignore_permissions=True)
	return {"cleaned": True}


@whitelist_for_tests(methods=["POST"])
def block_successor_round():
	_guard()
	workflow = frappe.get_doc("Workflow", PREFIX + " A")
	_ensure_master("Workflow Action Master", "Reject", {"workflow_action_name": "Reject"})
	_ensure_master("Role", EMPTY_ROLE, {"role_name": EMPTY_ROLE})
	workflow.append("transitions", {
		"state": STATES[1], "action": "Reject", "next_state": STATES[0],
		"allowed": EMPTY_ROLE, "custom_transition_uuid": "cypress-blocked-successor",
	})
	workflow.save(ignore_permissions=True)
	return {"blocked_state": STATES[1], "action": "Reject", "role": EMPTY_ROLE}
