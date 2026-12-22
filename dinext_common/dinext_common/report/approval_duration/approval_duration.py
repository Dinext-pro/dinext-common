"""Completed approval duration and open-round charts for monitored workflows."""

from frappe import _
from frappe.utils import add_days, get_datetime, getdate, now_datetime

from dinext_common.workflow_approval.api import (
	_control_rounds,
	approver_display_names,
	canonical_choice,
	get_monitored_tasks,
	get_monitoring_rows,
)
from dinext_common.workflow_approval.control import (
	aggregate_duration,
	aggregate_open_groups,
	duration_chart,
)
from dinext_common.workflow_approval.dashboard import get_card_scope, is_embedded_chart_request
from dinext_common.workflow_approval.pending import OPTIONAL_TRANSITIONS_FILTER, requires_mandatory_targets

CHART_CHOICES = ("Completed duration", "Open rounds")
GROUP_CHOICES = ("Document Type", "Approver", "Workflow")


def execute(filters=None):
	filters = filters or {}
	group_by = canonical_choice(filters.get("group_by"), GROUP_CHOICES)
	view = canonical_choice(filters.get("chart"), CHART_CHOICES)
	chart_only = is_embedded_chart_request()
	scope = {
		"workflow": filters.get("workflow"),
		"reference_doctype": filters.get("reference_doctype"),
	}
	mandatory = requires_mandatory_targets(filters)
	tasks = []
	if not chart_only or view != "Open rounds":
		start, end = _period(filters)
		tasks = get_monitored_tasks(
			{
				"status": "Completed",
				"completed_since": start,
				"completed_before": add_days(end, 1),
				**scope,
			},
			required_targets_only=mandatory,
		)
	open_rounds = []
	if view == "Open rounds":
		if group_by == "Approver":
			open_rounds = get_monitoring_rows({
				"round_status": "Open", **scope,
				OPTIONAL_TRANSITIONS_FILTER: filters.get(OPTIONAL_TRANSITIONS_FILTER),
			}, limit=None)
		else:
			open_rounds = _control_rounds("Open", get_card_scope(scope), required_targets_only=mandatory)
	names = approver_display_names(_approvers(tasks, open_rounds)) if group_by == "Approver" else {}
	rows = aggregate_duration(tasks, group_by, names)
	for row in rows:
		row["group_type"] = group_by
	chart_rows = (
		aggregate_open_groups(open_rounds, group_by, names)
		if view == "Open rounds"
		else rows
	)
	chart = duration_chart(chart_rows, view)
	if group_by == "Document Type":
		chart["data"]["labels"] = [_(label) for label in chart["data"]["labels"]]
	if chart_only:
		return [], [], None, _translated_chart(chart)
	return get_columns(), rows, None, _translated_chart(chart)


def get_columns():
	return [
		{"fieldname": "group_label", "label": _("Group"), "fieldtype": "Data"},
		{"fieldname": "manual_count", "label": _("Manual Decisions"), "fieldtype": "Int"},
		{"fieldname": "automatic_count", "label": _("Automatic Decisions"), "fieldtype": "Int"},
		{"fieldname": "avg_hours", "label": _("Average duration (hours)"), "fieldtype": "Float"},
		{"fieldname": "max_hours", "label": _("Maximum duration (hours)"), "fieldtype": "Float"},
	]


def _period(filters):
	today = getdate(now_datetime())
	start = (
		get_datetime(filters["completed_since"])
		if filters.get("completed_since")
		else getdate(filters.get("from_date") or add_days(today, -30))
	)
	end = getdate(filters.get("to_date") or today)
	return start, end


def _approvers(tasks, open_rounds) -> list[str]:
	idents = [task.get("approver") or task.get("user") for task in tasks]
	for row in open_rounds:
		for approver in (row.get("pending_approvers") or "").split(","):
			idents.append(approver.strip())
	return idents


def _translated_chart(chart):
	for dataset in chart["data"]["datasets"]:
		dataset["name"] = _(dataset["name"])
	return chart
