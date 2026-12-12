"""Permission-filtered detail, due-date cohorts and weekly discipline trend."""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe import _

from dinext_common.workflow_approval.control import REPORT_CHART_OPTIONS
from dinext_common.workflow_approval.dashboard import is_embedded_chart_request
from dinext_common.workflow_approval.deadlines.discipline import metrics
from dinext_common.workflow_approval.deadlines.errors import display_deadline_error
from dinext_common.workflow_approval.email_presentation import full_name


def execute(filters=None):
	filters = frappe._dict(filters or {})
	result = metrics(filters)
	chart = _trend_chart(result["rows"])
	if is_embedded_chart_request():
		return [], [], None, chart
	rows = result["rows"] + [
		row for row in result["all_rows"] if row["discipline_status"] in ("Error", "Unknown")
	]
	approvers = {row["approver"] for row in rows if row.get("approver")}
	groups = {}
	if approvers:
		requested = tuple(sorted(approvers))
		for path in frappe.get_hooks("workflow_approval_approver_group_providers"):
			for approver, group in frappe.get_attr(path)(requested).items():
				if approver in approvers and group:
					groups.setdefault(approver, group)
	for row in rows:
		row.update(
			approver_name=full_name(row["approver"]),
			user_group=groups.get(row["approver"]),
			state_label=_(row["workflow_state"]),
			result_label=_(row["discipline_status"]),
			deadline_error=display_deadline_error(row.get("deadline_error")),
		)
	group = filters.get("group_by")
	if group in ("approver", "user_group", "workflow", "workflow_state"):
		buckets = defaultdict(list)
		for row in rows:
			buckets[row.get(group) or _("Not specified")].append(row)
		data = []
		for key, items in buckets.items():
			eligible = [
				row for row in items if row["discipline_status"] in ("On Time", "Completed Late", "Overdue")
			]
			data.append(
				dict(
					group=full_name(key) if group == "approver" else _(key),
					count=len(eligible),
					on_time_percent=100
					* sum(row["discipline_status"] == "On Time" for row in eligible)
					/ len(eligible)
					if eligible
					else None,
					late=sum(row["discipline_status"] == "Completed Late" for row in items),
					overdue=sum(row["discipline_status"] == "Overdue" for row in items),
				)
			)
		columns = [
			dict(fieldname=field, label=_(label), fieldtype=kind, width=width)
			for field, label, kind, width in [
				("group", "Group", "Data", 220),
				("count", "Assignments", "Int", 110),
				("on_time_percent", "On-time approvals, %", "Percent", 170),
				("late", "Completed Late", "Int", 150),
				("overdue", "Overdue", "Int", 110),
			]
		]
	else:
		data = rows
		# These labels come from permission-filtered rows. Static links would
		# make Frappe require read access to the linked configuration doctypes.
		columns = [
			dict(fieldname=field, label=_(label), fieldtype=kind, width=width, **extra)
			for field, label, kind, width, extra in [
				("reference_doctype", "Document Type", "Data", 150, {}),
				("reference_name", "Document", "Dynamic Link", 180, {"options": "reference_doctype"}),
				("source_title", "Title", "Data", 200, {}),
				("workflow", "Workflow", "Data", 160, {}),
				("state_label", "State", "Data", 150, {}),
				("approver_name", "Approver", "Data", 180, {}),
				("user_group", "User Group", "Data", 150, {}),
				("deadline_started_at", "Assigned At", "Datetime", 165, {}),
				("deadline_due_at", "Deadline", "Datetime", 165, {}),
				("completed_at", "Decision At", "Datetime", 165, {}),
				("result_label", "Result", "Data", 160, {}),
				("delay_hours", "Delay, hours", "Float", 120, {}),
				("deadline_error", "Deadline Calculation Error", "Data", 280, {}),
			]
		]
	summary = [
		dict(
			label=_(label),
			value=result[key] if result[key] is not None else _("No observations"),
			datatype=("Data" if result[key] is None else "Percent") if key == "on_time_percent" else "Int",
			indicator=indicator,
		)
		for label, key, indicator in [
			("On-time approvals, %", "on_time_percent", "Green"),
			("Overdue", "open_overdue", "Red"),
			("Completed Late", "completed_late", "Orange"),
			("Deadline Calculation Error", "errors", "Orange"),
		]
	]
	return columns, data, None, chart, summary


def _trend_chart(rows):
	weeks = defaultdict(lambda: [0, 0])
	for row in rows:
		if row["discipline_status"] not in ("On Time", "Completed Late", "Overdue"):
			continue
		week = row["due_date"] - timedelta(days=row["due_date"].weekday())
		weeks[str(week)][0] += row["discipline_status"] == "On Time"
		weeks[str(week)][1] += 1
	labels = sorted(weeks)
	return dict(
		data=dict(
			labels=labels,
			datasets=[
				dict(
					name=_("On-time approvals, %"),
					values=[round(100 * weeks[key][0] / weeks[key][1], 1) for key in labels],
				)
			],
		),
		type="line",
		lineOptions=dict(showDots=len(labels) == 1),
		height=230,
		**REPORT_CHART_OPTIONS,
	)
