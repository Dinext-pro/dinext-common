"""Metadata definitions and validation for parallel Workflow approvals."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import uuid4

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.desk.query_report import get_reference_report

from dinext_common.workflow_approval.candidates import APPROVER_SOURCES, validate_approver_source
from dinext_common.workflow_approval.dashboard import get_filter_values, is_approval_report
from dinext_common.workflow_approval.pending import OPTIONAL_TRANSITIONS_FILTER
from dinext_common.workflow_approval.policy import normalize_policy, policy_from_legacy_flag

EMAIL_ENABLED_CONDITION = "eval:doc.send_email_alert"
GROUPED_EMAIL_CONDITION = (
	"eval:doc.send_email_alert && doc.custom_group_workflow_action_emails"
)
IMMEDIATE_EMAIL_CONDITION = (
	"eval:doc.send_email_alert && !doc.custom_group_workflow_action_emails"
)
DAILY_SEND_TIME_CONDITION = (
	"eval:doc.send_email_alert && doc.custom_group_workflow_action_emails"
	" && doc.custom_group_interval_unit=='Days'"
)


def get_workflow_approval_custom_fields() -> dict[str, list[dict[str, Any]]]:
	"""Return source definitions for Custom Fields owned by this capability."""
	custom_fields = {
		"Workflow Action Master": [
			{
				"fieldname": "custom_icon",
				"fieldtype": "Data",
				"insert_after": "workflow_action_name",
				"label": "Icon",
				"description": "Frappe icon name, for example: check, close, edit",
			},
		],
		"Workflow Transition": [
			{
				"fieldname": "custom_parallel_approval_section",
				"fieldtype": "Section Break",
				"insert_after": "send_email_to_creator",
				"label": "Parallel Approval",
			},
			{
				"fieldname": "custom_transition_uuid",
				"fieldtype": "Data",
				"hidden": 1,
				"insert_after": "custom_parallel_approval_section",
				"label": "Transition UUID",
				"read_only": 1,
			},
			{
				"default": "Any",
				"fieldname": "custom_parallel_approval_policy",
				"fieldtype": "Select",
				"in_list_view": 1,
				"insert_after": "custom_transition_uuid",
				"label": "Approval Policy",
				"options": "Any\nAll\nMinimum",
			},
			{
				"depends_on": "eval:doc.custom_parallel_approval_policy=='Minimum'",
				"fieldname": "custom_minimum_approvals",
				"fieldtype": "Int",
				"insert_after": "custom_parallel_approval_policy",
				"label": "Minimum Approvals",
				"mandatory_depends_on": "eval:doc.custom_parallel_approval_policy=='Minimum'",
				"non_negative": 1,
			},
			{
				"depends_on": "eval:doc.custom_parallel_approval_policy=='Minimum'",
				"fieldname": "custom_minimum_policy",
				"fieldtype": "Select",
				"insert_after": "custom_minimum_approvals",
				"label": "When Too Few Approvers Are Available",
				"options": "\nStrict\nUse Available Approvers",
				"description": "Strict keeps the configured minimum. An empty setting on an existing transition uses available approvers.",
			},
			{
				"default": "Role", "fieldname": "custom_approver_source", "fieldtype": "Select",
				"insert_after": "custom_minimum_policy", "label": "Approval Candidate Source",
				"options": "\n".join(APPROVER_SOURCES),
			},
			{
				"depends_on": "eval:['User Field', 'Child Table'].includes(doc.custom_approver_source)",
				"fieldname": "custom_approver_field", "fieldtype": "Select",
				"insert_after": "custom_approver_source", "label": "Approver User Field",
			},
			{
				"depends_on": "eval:doc.custom_approver_source=='User Group'",
				"fieldname": "custom_approver_group", "fieldtype": "Link", "options": "User Group",
				"insert_after": "custom_approver_field", "label": "Approver User Group",
			},
			{
				"depends_on": "eval:doc.custom_approver_source=='Registered Source'",
				"fieldname": "custom_approver_provider", "fieldtype": "Select",
				"insert_after": "custom_approver_group", "label": "Registered Approval Source",
			},
			{
				"default": "0",
				"fieldname": "custom_comment_is_required",
				"fieldtype": "Check",
				"insert_after": "custom_approver_provider",
				"label": "Comment Is Required",
			},
			{
				"default": "0",
				"fieldname": "custom_reset_on_change",
				"fieldtype": "Check",
				"insert_after": "custom_comment_is_required",
				"label": "Reset Approvals On Change",
			},
			{
				"default": "0",
				"fieldname": "custom_auto_complete_unchanged",
				"fieldtype": "Check",
				"insert_after": "custom_reset_on_change",
				"label": "Auto Complete Unchanged",
			},
			{
				"fieldname": "custom_all_users_with_role",
				"fieldtype": "Check",
				"hidden": 1,
				"insert_after": "custom_auto_complete_unchanged",
				"label": "All Users",
				"read_only": 1,
			},
		],
		"Workflow": [
			{
				"default": "0", "fieldname": "custom_recheck_approver_eligibility", "fieldtype": "Check",
				"insert_after": "custom_approval_monitor_roles", "label": "Recheck Eligibility Before Voting",
				"description": "The assigned user's current role, condition and source must still qualify when they vote.",
			},
			{
				"fieldname": "custom_approval_fingerprint_section",
				"fieldtype": "Section Break",
				"insert_after": "workflow_state_field",
				"label": "Approval Content Snapshot",
			},
			{
				"fieldname": "custom_fingerprint_excluded_fields",
				"fieldtype": "Table",
				"insert_after": "custom_approval_fingerprint_section",
				"label": "Fields Excluded from Snapshot",
				"options": "Workflow Fingerprint Exclusion",
				"description": "These fields are excluded for all transitions of this Workflow, in addition to application hooks and system fields.",
			},
			{
				"depends_on": EMAIL_ENABLED_CONDITION,
				"fieldname": "custom_workflow_approval_email_section",
				"fieldtype": "Section Break",
				"insert_after": "custom_activation_condition",
				"label": "Workflow Approval Email",
			},
			{
				"default": "0",
				"depends_on": EMAIL_ENABLED_CONDITION,
				"fieldname": "custom_group_workflow_action_emails",
				"fieldtype": "Check",
				"insert_after": "custom_workflow_approval_email_section",
				"label": "Group Workflow Action Emails",
			},
			{
				"depends_on": IMMEDIATE_EMAIL_CONDITION,
				"fieldname": "custom_workflow_action_email_template",
				"fieldtype": "Link",
				"insert_after": "custom_group_workflow_action_emails",
				"label": "Workflow Action Email Template",
				"options": "Email Template",
			},
			{
				"default": "0",
				"depends_on": IMMEDIATE_EMAIL_CONDITION,
				"fieldname": "custom_attach_document_pdf",
				"fieldtype": "Check",
				"insert_after": "custom_workflow_action_email_template",
				"label": "Attach Document PDF",
			},
			{
				"depends_on": GROUPED_EMAIL_CONDITION,
				"fieldname": "custom_group_interval_unit",
				"fieldtype": "Select",
				"insert_after": "custom_attach_document_pdf",
				"label": "Digest Interval Unit",
				"mandatory_depends_on": GROUPED_EMAIL_CONDITION,
				"options": "Hours\nDays",
			},
			{
				"depends_on": GROUPED_EMAIL_CONDITION,
				"fieldname": "custom_group_interval_value",
				"fieldtype": "Int",
				"insert_after": "custom_group_interval_unit",
				"label": "Digest Interval",
				"mandatory_depends_on": GROUPED_EMAIL_CONDITION,
				"non_negative": 1,
			},
			{
				"depends_on": DAILY_SEND_TIME_CONDITION,
				"fieldname": "custom_group_send_time",
				"fieldtype": "Time",
				"insert_after": "custom_group_interval_value",
				"label": "Digest Send Time",
				"mandatory_depends_on": DAILY_SEND_TIME_CONDITION,
			},
			{
				"depends_on": GROUPED_EMAIL_CONDITION,
				"fieldname": "custom_group_email_template",
				"fieldtype": "Link",
				"insert_after": "custom_group_send_time",
				"label": "Digest Email Template",
				"options": "Email Template",
			},
			{
				"depends_on": GROUPED_EMAIL_CONDITION,
				"fieldname": "custom_group_schedule_anchor",
				"fieldtype": "Datetime",
				"insert_after": "custom_group_email_template",
				"label": "Digest Schedule Anchor",
				"read_only": 1,
			},
			{
				"fieldname": "custom_approval_monitoring_section",
				"fieldtype": "Section Break",
				"insert_after": "custom_group_schedule_anchor",
				"label": "Approval Monitoring",
			},
			{
				"fieldname": "custom_approval_monitor_roles",
				"fieldtype": "Table",
				"insert_after": "custom_approval_monitoring_section",
				"label": "Approval Monitor Roles",
				"options": "Has Role",
			},
		],
		"Workflow Action": [
			{
				"fieldname": "custom_workflow_task",
				"fieldtype": "Link",
				"hidden": 1,
				"insert_after": "user",
				"label": "Workflow Task",
				"options": "Workflow Task",
				"read_only": 1,
			},
			{
				"fieldname": "custom_approval_round_id",
				"fieldtype": "Data",
				"hidden": 1,
				"insert_after": "custom_workflow_task",
				"label": "Approval Round ID",
				"read_only": 1,
			},
			{
				"fieldname": "custom_notification_mode",
				"fieldtype": "Select",
				"hidden": 1,
				"insert_after": "custom_approval_round_id",
				"label": "Notification Mode",
				"options": "Immediate\nDigest",
				"read_only": 1,
			},
			{
				"fieldname": "custom_notification_status",
				"fieldtype": "Select",
				"hidden": 1,
				"insert_after": "custom_notification_mode",
				"label": "Notification Status",
				"options": "Pending\nEnqueued\nSkipped\nFailed",
				"read_only": 1,
			},
			{
				"fieldname": "custom_last_digest_slot",
				"fieldtype": "Datetime",
				"hidden": 1,
				"insert_after": "custom_notification_status",
				"label": "Last Digest Slot",
				"read_only": 1,
			},
			{
				"fieldname": "custom_delivery_key",
				"fieldtype": "Data",
				"hidden": 1,
				"insert_after": "custom_last_digest_slot",
				"label": "Delivery Key",
				"read_only": 1,
			},
		],
	}
	from dinext_common.workflow_approval.email_metadata import extend_email_fields

	extend_email_fields(custom_fields)
	from dinext_common.workflow_approval.deadlines.metadata import transition_fields
	custom_fields["Workflow Transition"].extend(transition_fields())
	for fields in custom_fields.values():
		for field in fields:
			field.setdefault("module", "Dinext Common")
	return custom_fields


def ensure_workflow_fingerprint_fields() -> None:
	"""Install only the Workflow snapshot editor fields without changing its rows."""
	fields = [
		field
		for field in get_workflow_approval_custom_fields()["Workflow"]
		if field["fieldname"] in {
			"custom_approval_fingerprint_section", "custom_fingerprint_excluded_fields",
		}
	]
	create_custom_fields({"Workflow": fields}, ignore_validate=True, update=True)


def ensure_workflow_candidate_fields() -> None:
	"""Install the new settings in time for fixture import without rewriting configured rows."""
	fields = get_workflow_approval_custom_fields()
	transition_fields = {"custom_minimum_policy", "custom_approver_source", "custom_approver_field",
		"custom_approver_group", "custom_approver_provider"}
	create_custom_fields({
		"Workflow": [row for row in fields["Workflow"] if row["fieldname"] == "custom_recheck_approver_eligibility"],
		"Workflow Transition": [row for row in fields["Workflow Transition"] if row["fieldname"] in transition_fields],
	}, ignore_validate=True, update=True)


def ensure_workflow_approval_custom_fields() -> None:
	"""Create or update Custom Fields before exporting fixtures."""
	create_custom_fields(
		get_workflow_approval_custom_fields(),
		ignore_validate=True,
		update=True,
	)
	from dinext_common.workflow_approval.email_metadata import ensure_state_email_properties

	ensure_state_email_properties()


def ensure_workflow_approval_email_templates() -> None:
	"""Install editable defaults used when a Workflow has no custom template."""
	from dinext_common.workflow_approval.email_templates import default_email_templates, is_known_default_template

	for name, values in default_email_templates().items():
		if frappe.db.exists("Email Template", name):
			existing = frappe.get_doc("Email Template", name)
			if is_known_default_template(name, existing):
				existing.update(values)
				existing.save(ignore_permissions=True)
			continue
		frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": name,
				"use_html": 1,
				**values,
			}
		).insert(ignore_permissions=True)


def _standard_records(folder):
	"""Read the same module exports used by the Frappe model and dashboard syncs."""
	module_folder = Path(frappe.get_module_path("Dinext Common", folder))
	for filename in module_folder.glob("*/*.json"):
		yield json.loads(filename.read_text(encoding="utf-8"))


def _existing_standard_record(definition):
	doctype, name = definition["doctype"], definition["name"]
	if not frappe.db.exists(doctype, name):
		return None
	doc = frappe.get_doc(doctype, name)
	if doc.module == definition["module"] and doc.is_standard == definition["is_standard"]:
		return doc
	return None


def _upgrade_approval_chart(definition):
	if definition["chart_type"] != "Custom" or not definition.get("source"):
		return
	if frappe.db.get_value("Dashboard Chart Source", definition["source"], "module") != definition["module"]:
		return
	chart = _existing_standard_record(definition)
	if not chart:
		return

	updates = {}
	if chart.chart_type == "Report":
		if not chart.report_name or not frappe.db.exists("Report", chart.report_name):
			return
		linked_report = frappe.get_doc("Report", chart.report_name)
		report = get_reference_report(linked_report)
		if not is_approval_report(report):
			return
		if frappe.db.get_value("Dashboard Chart Source", report.name, "module") != definition["module"]:
			return

		config = chart.filters_json
		if not config and definition["source"] == report.name:
			config = definition.get("filters_json")
		filters = dict(get_filter_values(config))
		filters.pop("report_name", None)
		filters.pop(OPTIONAL_TRANSITIONS_FILTER, None)
		updates.update({
			"chart_type": "Custom",
			"source": report.name,
			"report_name": linked_report.name if linked_report.name != report.name else None,
			"filters_json": frappe.as_json(filters),
		})
	elif chart.chart_type != "Custom" or not chart.source:
		return
	elif chart.source != definition["source"] and (
		frappe.db.get_value("Dashboard Chart Source", chart.source, "module") != definition["module"]
	):
		return

	default_options = get_filter_values(definition.get("custom_options"))
	options = get_filter_values(chart.custom_options)
	animation_options = {
		key: default_options[key]
		for key in ("animate", "disableEntryAnimation")
		if key in default_options and key not in options
	}
	if animation_options:
		updates["custom_options"] = frappe.as_json({**options, **animation_options})

	if updates:
		frappe.db.set_value("Dashboard Chart", chart.name, updates, update_modified=False)
		if "chart_type" in updates and not chart.roles:
			for role in definition["roles"]:
				chart.append("roles", role).db_insert()
		frappe.clear_document_cache("Dashboard Chart", chart.name)


def _upgrade_approval_card(definition):
	from dinext_common.workflow_approval.permissions import (
		MONITORING_APPROVAL_CARD_METHODS,
		PUBLIC_APPROVAL_CARD_METHODS,
	)

	method = definition.get("method")
	is_monitoring = method in MONITORING_APPROVAL_CARD_METHODS
	if not is_monitoring and method not in PUBLIC_APPROVAL_CARD_METHODS:
		return
	card = _existing_standard_record(definition)
	if not card or card.type != "Custom" or card.method != method:
		return
	updates = {}
	if card.document_type in (None, "", "User Timesheet Position"):
		updates["document_type"] = definition["document_type"]
	if not card.filters_config:
		updates["filters_config"] = definition["filters_config"]
	if not card.filters_json:
		updates["filters_json"] = definition["filters_json"]
	if is_monitoring:
		if card.is_public:
			updates["is_public"] = 0
		if card.owner != "Administrator":
			updates["owner"] = "Administrator"
	if updates:
		frappe.db.set_value("Number Card", card.name, updates, update_modified=False)
		frappe.clear_document_cache("Number Card", card.name)


def _upgrade_approval_report_filters():
	for definition in _standard_records("report"):
		if definition.get("ref_doctype") != "Workflow Task" or not definition.get("filters"):
			continue
		report = _existing_standard_record(definition)
		if not report or report.ref_doctype != "Workflow Task":
			continue
		existing = {row.fieldname: row for row in report.filters}
		changed = False
		if definition["name"] == "My Approvals" and "queue_page" in existing:
			frappe.db.delete("Report Filter", {
				"parent": report.name, "parenttype": "Report", "parentfield": "filters", "fieldname": "queue_page",
			})
			changed = True
		for field in definition["filters"]:
			if field["fieldname"] not in (OPTIONAL_TRANSITIONS_FILTER, "created_on", "completed_since", "action"):
				continue
			old = existing.get(field["fieldname"])
			if not old:
				report.append("filters", field).db_insert()
				changed = True
			elif field["fieldname"] == "action" and field["fieldtype"] == "Data" and old.fieldtype == "Link":
				# Older installs required Workflow setup access to filter the personal queue.
				frappe.db.set_value("Report Filter", old.name, {"fieldtype": "Data", "options": ""})
				changed = True
		if changed:
			frappe.clear_document_cache("Report", report.name)


def ensure_workflow_approval_desk_records() -> None:
	"""Update legacy approval records while retaining local widget settings."""
	_upgrade_approval_report_filters()
	for definition in _standard_records("dashboard_chart"):
		_upgrade_approval_chart(definition)
	for definition in _standard_records("number_card"):
		_upgrade_approval_card(definition)

	from dinext_common.workflow_approval.report_access import ensure_live_workflow_reports

	ensure_live_workflow_reports()


def ensure_transition_identity() -> None:
	"""Fill an empty policy or UUID after fixture sync without replacing a UUID."""
	if not frappe.db.table_exists("Workflow Transition"):
		return
	if not frappe.db.has_column("Workflow Transition", "custom_transition_uuid"):
		return
	for row in frappe.db.get_all(
		"Workflow Transition",
		fields=[
			"name",
			"custom_all_users_with_role",
			"custom_parallel_approval_policy",
			"custom_transition_uuid",
		],
	):
		updates = {}
		if not row.custom_parallel_approval_policy:
			updates["custom_parallel_approval_policy"] = policy_from_legacy_flag(
				row.custom_all_users_with_role
			)
		if not row.custom_transition_uuid:
			updates["custom_transition_uuid"] = str(uuid4())
		if updates:
			frappe.db.set_value(
				"Workflow Transition",
				row.name,
				updates,
				update_modified=False,
			)


def _roles(rows: Iterable[object]) -> list[str]:
	return [
		str(row.get("role") if isinstance(row, dict) else getattr(row, "role", "") or "").strip()
		for row in rows
	]


def preserve_fixture_candidate_settings(doc, method=None):
	"""Retain saved candidate and quorum rules for the same transition UUID."""
	if not frappe.flags.in_fixtures or not frappe.db.exists("Workflow", doc.name):
		return
	existing = frappe.get_doc("Workflow", doc.name)
	doc.custom_recheck_approver_eligibility = existing.get("custom_recheck_approver_eligibility")
	by_uuid = {row.custom_transition_uuid: row for row in existing.transitions if row.custom_transition_uuid}
	for row in doc.transitions:
		if original := by_uuid.get(row.custom_transition_uuid):
			for field in (
				"custom_minimum_policy", "custom_approver_source", "custom_approver_field",
				"custom_approver_group", "custom_approver_provider",
			):
				row.set(field, original.get(field))


def validate_workflow_configuration(workflow: object) -> None:
	"""Validate and normalize parallel transition and notification settings."""
	uuids: set[str] = set()
	previous = workflow.get_doc_before_save() if hasattr(workflow, "get_doc_before_save") else None
	if previous is None and getattr(workflow, "flags", None) and frappe.flags.in_fixtures:
		previous = workflow.flags.get("workflow_before_fixture_import")
	saved_uuids = {row.custom_transition_uuid for row in getattr(previous, "transitions", ())}
	for transition in getattr(workflow, "transitions", []) or []:
		new_transition = getattr(transition, "is_new", lambda: not getattr(transition, "custom_transition_uuid", None))()
		raw_policy = getattr(transition, "custom_parallel_approval_policy", None)
		if raw_policy is None or str(raw_policy).strip() == "":
			policy = policy_from_legacy_flag(
				getattr(transition, "custom_all_users_with_role", None)
			)
		else:
			policy = normalize_policy(raw_policy)
		setattr(transition, "custom_parallel_approval_policy", policy)
		if not getattr(transition, "custom_transition_uuid", None):
			setattr(transition, "custom_transition_uuid", str(uuid4()))

		transition_uuid = str(getattr(transition, "custom_transition_uuid", ""))
		if transition_uuid in uuids:
			raise ValueError("Workflow transition UUIDs must be unique")
		uuids.add(transition_uuid)

		minimum = getattr(transition, "custom_minimum_approvals", None)
		if policy == "Minimum":
			try:
				minimum = int(minimum)
			except (TypeError, ValueError):
				raise ValueError("Minimum approvals must be a positive integer")
			if minimum <= 0:
				raise ValueError("Minimum approvals must be a positive integer")
			setattr(transition, "custom_minimum_approvals", minimum)
			minimum_policy = getattr(transition, "custom_minimum_policy", None)
			if minimum_policy and minimum_policy not in {"Strict", "Use Available Approvers"}:
				raise ValueError("Select a valid minimum quorum policy")
			if not minimum_policy and new_transition and transition_uuid not in saved_uuids:
				transition.custom_minimum_policy = "Strict"
		if getattr(transition, "custom_approver_source", None) not in (None, "", "Role"):
			validate_approver_source(workflow.document_type, transition)

	monitor_roles = _roles(getattr(workflow, "custom_approval_monitor_roles", []) or [])
	if any(not role for role in monitor_roles) or len(monitor_roles) != len(set(monitor_roles)):
		raise ValueError("Approval monitor roles must be non-empty and unique")

	from dinext_common.workflow_approval.email_settings import prepare_email_profiles

	prepare_email_profiles(workflow, previous, now=frappe.utils.now_datetime)
	from dinext_common.workflow_approval.deadlines.metadata import prepare_settings
	prepare_settings(workflow, previous=previous)
	if getattr(workflow, "custom_group_workflow_action_emails", False):
		workflow.custom_attach_document_pdf = 0


def validate_workflow_doc(doc: object, method: str | None = None) -> None:
	"""Frappe hook that exposes validation failures as translated messages."""
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled

	from dinext_common.workflow_approval.exclusions import validate_exclusions

	try:
		validate_exclusions(doc)
		if is_engine_enabled():
			validate_workflow_configuration(doc)
	except ValueError as exc:
		from dinext_common.workflow_approval.deadlines.errors import display_deadline_error

		frappe.throw(_(display_deadline_error(str(exc))))
