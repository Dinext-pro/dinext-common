"""Source-aware personal approval queue with quorum progress."""

from __future__ import annotations

from collections import Counter

import frappe
from frappe import _
from frappe.utils import cint, date_diff, now_datetime

from dinext_common.workflow_approval.api import get_personal_queue
from dinext_common.workflow_approval.control import REPORT_CHART_OPTIONS
from dinext_common.workflow_approval.pending import requires_mandatory_targets

QUEUE_PAGE_SIZE = 100


def execute(filters=None):
	filters = frappe._dict(filters or {})
	page = max(0, cint(filters.queue_page))
	offset = max(0, page - 1) * QUEUE_PAGE_SIZE
	filter_after_loading = bool(filters.action or filters.minimum_age)
	paging = {"limit": QUEUE_PAGE_SIZE, "offset": offset} if page and not filter_after_loading else {}
	rows = get_personal_queue(
		filters, include_transitions=True, required_targets_only=requires_mandatory_targets(filters), **paging
	)
	completed = _completed_votes({row.approval_round_id for row in rows})
	for row in rows:
		manifest = frappe.parse_json(row.round_manifest or {}) or {}
		row.available_actions = ", ".join(
			dict.fromkeys(transition["action"] for transition in row.available_transitions)
		)
		row.progress_transitions = [
			{**transition, "votes": completed[(row.approval_round_id, transition.get("transition_uuid"))]}
			for transition in manifest.get("transitions") or ()
		]
		row.progress = _progress(row.progress_transitions)
		row.age_days = max(0, date_diff(now_datetime(), row.creation))
	rows = [row for row in rows if _matches(row, filters)]
	if page and filter_after_loading:
		rows = rows[offset : offset + QUEUE_PAGE_SIZE]
	counts = Counter(row.reference_doctype for row in rows)
	chart = {
		"data": {
			"labels": [_(label) for label in counts],
			"datasets": [{"name": _("Pending on this page") if page else _("Pending"), "values": list(counts.values())}],
		},
		"type": "bar",
		**REPORT_CHART_OPTIONS,
	}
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
