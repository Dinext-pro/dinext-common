"""Source-aware personal approval queue with quorum progress."""

from __future__ import annotations

from collections import Counter

import frappe
from frappe import _
from frappe.utils import cint, date_diff, now_datetime

from dinext_common.workflow_approval.api import get_personal_queue
from dinext_common.workflow_approval.control import REPORT_CHART_OPTIONS
from dinext_common.workflow_approval.dashboard import is_embedded_chart_request, uses_configured_report_rows
from dinext_common.workflow_approval.pending import requires_mandatory_targets


def execute(filters=None):
	filters = frappe._dict(filters or {})
	chart_only = is_embedded_chart_request()
	selection = (
		{"fields": ("reference_doctype", "creation", "workflow", "workflow_state")}
		if chart_only and not filters.action else {}
	)
	rows = get_personal_queue(
		filters, include_transitions=not chart_only or bool(filters.action),
		required_targets_only=requires_mandatory_targets(filters), **selection,
	)
	now = now_datetime()
	for row in rows:
		row.age_days = max(0, date_diff(now, row.creation))
	rows = [row for row in rows if _matches(row, filters)]
	counts = Counter(row.reference_doctype for row in rows)
	chart = {
		"data": {
			"labels": [_(label) for label in counts],
			"datasets": [{"name": _("Pending"), "values": list(counts.values())}],
		},
		"type": "bar",
		**REPORT_CHART_OPTIONS,
	}
	if chart_only:
		return [], [], None, chart
	keep_report_fields = uses_configured_report_rows()
	completed = _completed_votes({row.approval_round_id for row in rows})
	for row in rows:
		manifest = frappe.parse_json(row.get("round_manifest") or {}) or {}
		if not keep_report_fields:
			row.pop("round_manifest", None)
		row.available_actions = ", ".join(
			dict.fromkeys(transition["action"] for transition in row.available_transitions)
		)
		row.progress_transitions = [
			{
				**(transition if keep_report_fields else {}),
				"action": transition["action"],
				"threshold": transition["threshold"],
				"transition_uuid": transition.get("transition_uuid"),
				"votes": completed[(row.approval_round_id, transition.get("transition_uuid"))],
			}
			for transition in manifest.get("transitions") or ()
		]
		row.progress = _progress(row.progress_transitions)
	return get_columns(), rows, None, chart


def _completed_votes(round_ids: set[str]) -> Counter:
	if not round_ids:
		return Counter()
	return Counter(
		(row.approval_round_id, row.transition_uuid)
		for row in frappe.get_all(
			"Workflow Task",
			filters={
				"approval_round_id": ("in", tuple(round_ids)),
				"status": "Completed",
			},
			fields=["approval_round_id", "transition_uuid"],
		)
	)


def _progress(transitions: list[dict]) -> str:
	return "; ".join(
		f"{row['action']} {row['votes']}/{int(row['threshold'])}"
		for row in transitions
	)


def _matches(row, filters) -> bool:
	return all(
		(
			not filters.workflow or row.workflow == filters.workflow,
			not filters.reference_doctype
			or row.reference_doctype == filters.reference_doctype,
			not filters.workflow_state or row.workflow_state == filters.workflow_state,
			not filters.action
			or any(transition["action"] == filters.action for transition in row.available_transitions),
			not filters.minimum_age or row.age_days >= cint(filters.minimum_age),
		)
	)


def get_columns():
	return [
		{"fieldname": "reference_doctype", "label": _("Document Type"), "fieldtype": "Data"},
		{"fieldname": "reference_name", "label": _("Document"), "fieldtype": "Dynamic Link", "options": "reference_doctype"},
		{"fieldname": "source_title", "label": _("Title"), "fieldtype": "Data"},
		{"fieldname": "workflow", "label": _("Workflow"), "fieldtype": "Data"},
		{"fieldname": "workflow_state", "label": _("State"), "fieldtype": "Data"},
		{"fieldname": "available_actions", "label": _("Available Actions"), "fieldtype": "Data"},
		{"fieldname": "progress", "label": _("Progress"), "fieldtype": "Data"},
		{"fieldname": "creation", "label": _("Created"), "fieldtype": "Datetime"},
		{"fieldname": "age_days", "label": _("Age (days)"), "fieldtype": "Int"},
	]
