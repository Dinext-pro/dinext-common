"""Source-aware personal approval history report."""

from __future__ import annotations

from collections import Counter

import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime

from dinext_common.workflow_approval.api import HISTORY_FIELDS, get_personal_history
from dinext_common.workflow_approval.control import REPORT_CHART_OPTIONS
from dinext_common.workflow_approval.dashboard import uses_configured_report_rows
from dinext_common.workflow_approval.pending import requires_mandatory_targets

REPORT_FIELDS = tuple(field for field in HISTORY_FIELDS if field != "round_manifest")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date = getdate(filters.from_date) if filters.from_date else None
	to_date = getdate(filters.to_date) if filters.to_date else None
	if not filters.completed_since:
		today = now_datetime()
		from_date = from_date or getdate(add_days(today, -30))
		to_date = to_date or getdate(today)
	def matches(row):
		return _matches(row, filters, from_date, to_date)

	rows = get_personal_history(
		filters, required_targets_only=requires_mandatory_targets(filters), predicate=matches,
		fields=HISTORY_FIELDS if uses_configured_report_rows() else REPORT_FIELDS,
	)
	for row in rows:
		row.event_at = row.completed_at or row.cancelled_at
		comment = (row.vote_comment or "")[:240]
		row.vote_comment = f"'{comment}" if comment.startswith(("=", "+", "-", "@")) else comment
	return get_columns(), rows, None, _chart(rows)


def _chart(rows):
	sources = sorted({row.completion_source or row.status for row in rows})
	dates = sorted({str(getdate(row.event_at)) for row in rows if row.event_at})
	counts = Counter(
		(str(getdate(row.event_at)), row.completion_source or row.status)
		for row in rows
		if row.event_at
	)
	return {
		"data": {
			"labels": dates,
			"datasets": [
				{
					"name": _(source, context="Approval completion source") if source in {"Manual", "Bulk", "Signed Link", "Automatic Unchanged", "Carried"} else _(source),
					"values": [counts[(date, source)] for date in dates],
				}
				for source in sources
			],
		},
		"type": "line",
		**REPORT_CHART_OPTIONS,
	}


def _matches(row, filters, from_date, to_date):
	event_at = row.completed_at or row.cancelled_at
	completed_date = getdate(event_at) if event_at else None
	return all(
		(
			not filters.workflow or row.workflow == filters.workflow,
			not filters.reference_doctype
			or row.reference_doctype == filters.reference_doctype,
			not filters.action or row.action == filters.action,
			not filters.completion_source
			or row.completion_source == filters.completion_source,
			completed_date is None
			or (
				(from_date is None or from_date <= completed_date)
				and (to_date is None or completed_date <= to_date)
			),
		)
	)


def get_columns():
	return [
		{"fieldname": "name", "label": _("Task"), "fieldtype": "Link", "options": "Workflow Task"},
		{"fieldname": "reference_doctype", "label": _("Document Type"), "fieldtype": "Data"},
		{"fieldname": "reference_name", "label": _("Document"), "fieldtype": "Dynamic Link", "options": "reference_doctype"},
		{"fieldname": "source_title", "label": _("Title"), "fieldtype": "Data"},
		{"fieldname": "workflow", "label": _("Workflow"), "fieldtype": "Data"},
		{"fieldname": "action", "label": _("Action"), "fieldtype": "Data"},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data"},
		{"fieldname": "performed_by", "label": _("Performed By"), "fieldtype": "Link", "options": "User"},
		{"fieldname": "performed_as", "label": _("Acted As"), "fieldtype": "Link", "options": "User"},
		{"fieldname": "completion_source", "label": _("Completion Source"), "fieldtype": "Data"},
		{"fieldname": "event_at", "label": _("Completed At"), "fieldtype": "Datetime"},
		{"fieldname": "vote_comment", "label": _("Comment"), "fieldtype": "Small Text"},
		{"fieldname": "reused_from_workflow_task", "label": _("Reused From"), "fieldtype": "Link", "options": "Workflow Task"},
	]
