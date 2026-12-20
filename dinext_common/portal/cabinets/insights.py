"""Permission-scoped summaries for the personal and manager workspaces."""

from collections import Counter
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_system_timezone, getdate, now_datetime

from dinext_common.portal.cabinets import data
from dinext_common.portal.cabinets.widgets import actor, list_link, route, team
from dinext_common.workflow_approval.api import get_personal_queue
from dinext_common.workflow_approval.deadlines.discipline import task_deadline_status


def point_series(rows, today, weeks):
	"""Signed weekly changes, including corrections, aligned to this week's Monday."""
	start = today - timedelta(days=today.weekday() + (weeks - 1) * 7)
	series = [0] * weeks
	month = 0
	for row in rows:
		day = getdate(row.creation)
		if day > today:
			continue
		if day >= today.replace(day=1):
			month += row.points
		if day >= start:
			series[(day - start).days // 7] += row.points
	return series, month


def energy(workspace, options):
	from frappe.social.doctype.energy_point_log.energy_point_log import get_energy_points
	from frappe.social.doctype.energy_point_settings.energy_point_settings import is_energy_point_enabled

	user = frappe.session.user
	if user == "Guest" or not actor() or not is_energy_point_enabled():
		return
	today = getdate()
	weeks = min(52, max(1, cint(options.get("weeks")) or 8))
	values = get_energy_points(user)
	result = {
		"balance": values.get("energy_points") or 0,
		"link": route("Points History", ["user-profile", user]),
	}
	if frappe.has_permission("Energy Point Log", "read"):
		rows = data.read(
			"Energy Point Log",
			["creation", "points"],
			{
				"user": user,
				"type": ["!=", "Review"],
				"creation": [">=", min(today.replace(day=1), add_days(today, -7 * weeks))],
			},
			order_by="creation asc",
		)
		result["series"], result["month"] = point_series(rows, today, weeks)
	return result


def achievements(workspace, options):
	from frappe.desk.page.user_profile.user_profile import get_energy_points_list
	from frappe.social.doctype.energy_point_settings.energy_point_settings import is_energy_point_enabled

	if not actor() or not is_energy_point_enabled() or not frappe.has_permission("Energy Point Log", "read"):
		return
	user = frappe.session.user
	rows = get_energy_points_list(0, data.item_limit(options, 4), user)
	return {
		"items": [
			{
				"label": row.reason or row.rule or _(row.type),
				"points": row.points,
				"date": row.creation,
			}
			for row in rows
		],
		"link": route("Points History", ["user-profile", user]),
	}


def unique_decisions(tasks, leaves, now, timezone):
	"""One document may be assigned through both Workflow Task and HRMS."""
	by_doc = {}
	for task in sorted(
		tasks, key=lambda row: (not row.deadline_due_at, row.deadline_due_at or row.creation, row.creation)
	):
		key = (task.reference_doctype, task.reference_name)
		if key not in by_doc:
			by_doc[key] = {
				"label": task.source_title or task.reference_name,
				"kind": _(task.reference_doctype),
				"route": ["Form", *key],
				"overdue": task_deadline_status(task, now=now, site_timezone=timezone) == "Overdue",
				"due": task.deadline_due_at,
				"created": task.creation,
			}
	for leave in leaves:
		key = ("Leave Application", leave.name)
		item = by_doc.setdefault(key, {"route": ["Form", *key], "created": leave.creation})
		item.update(
			label=leave.employee_name,
			employee=leave.employee,
			from_date=leave.from_date,
			to_date=leave.to_date,
			days=leave.total_leave_days,
		)
	return sorted(
		by_doc.values(), key=lambda x: (not x.get("overdue"), not x.get("due"), x.get("due") or x["created"])
	)


def decisions(workspace, options):
	if not actor():
		return
	from dinext_common.dinext_dashboard.providers.access import HubAccess

	queue = HubAccess().card_route("Workspace", "My Approvals")
	filters = {"reference_doctype": "Leave Application"} if cint(options.get("leave_only")) else None
	tasks = (
		get_personal_queue(
			filters=filters,
			fields=[
				"name",
				"reference_doctype",
				"reference_name",
				"source_title",
				"creation",
				"status",
				"deadline_due_at",
				"deadline_error",
			]
		)
		if queue
		else []
	)
	leaves = data.read(
		"Leave Application",
		["name", "employee", "employee_name", "from_date", "to_date", "total_leave_days", "creation"],
		{"leave_approver": frappe.session.user, "status": "Open", "docstatus": 0},
		order_by="creation asc",
	)
	rows = unique_decisions(tasks, leaves, now_datetime(), get_system_timezone())
	items = rows[: data.item_limit(options, 3)]
	photos = data.employee_photos(tuple(sorted({row["employee"] for row in items if row.get("employee")})))
	for item in items:
		item["photo"] = photos.get(item.pop("employee", None))
		item.pop("created")
	return {
		"count": len(rows),
		"overdue": sum(bool(row.get("overdue")) for row in rows),
		"items": items,
		"links": [{"label": _("My Approvals"), "url": queue}] if queue else [],
	}


def return_date(employee, end, rows):
	"""Use HRMS leave and the employee or company holiday list. Never assume weekends."""
	from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

	calendar = get_holiday_list_for_employee(employee, raise_exception=False)
	if not calendar:
		return None
	day = add_days(getdate(end), 1)
	last = getdate(frappe.get_cached_value("Holiday List", calendar, "to_date"))
	holidays = set(
		frappe.get_all(
			"Holiday", filters={"parent": calendar, "holiday_date": [">=", day]}, pluck="holiday_date"
		)
	)
	periods = [
		(getdate(row.from_date), getdate(row.to_date))
		for row in rows
		if row.employee == employee and not row.half_day
	]
	while day <= last:
		if day not in holidays and not any(start <= day <= finish for start, finish in periods):
			return day
		day = add_days(day, 1)
	return None


def team_today(workspace, options):
	members = team(actor())
	if not members:
		return
	today = getdate()
	days = min(366, max(1, cint(options.get("days")) or 28))
	last = add_days(today, days - 1)
	rows = data.read(
		"Leave Application",
		["name", "employee", "from_date", "to_date", "half_day"],
		{
			"employee": ["in", list(members)],
			"from_date": ["<=", last],
			"to_date": [">=", today],
			"status": "Approved",
			"docstatus": 1,
		},
		order_by="from_date asc, to_date asc",
	)
	# Only count a person once, even for two half days or overlapping leave records.
	active = set()
	intervals = {}
	for row in rows:
		start, end = getdate(row.from_date), getdate(row.to_date)
		if start <= today <= end:
			active.add(row.employee)
		for offset in range((min(last, end) - max(today, start)).days + 1):
			day = add_days(max(today, start), offset)
			intervals.setdefault(day, set()).add(row.employee)
	peak = max(intervals, key=lambda day: len(intervals[day]), default=None)
	items = rows[: data.item_limit(options, 4)]
	photos = data.employee_photos(tuple(sorted({row.employee for row in items})))
	return {
		"count": len(members),
		"today": len(active) if frappe.has_permission("Leave Application", "read") else None,
		"today_date": today,
		"peak": {"day": peak, "count": len(intervals[peak])} if peak and len(intervals[peak]) > 1 else None,
		"items": [
			{
				"label": members[row.employee].employee_name,
				"photo": photos.get(row.employee),
				"from_date": row.from_date,
				"to_date": row.to_date,
				"half_day": row.half_day,
				"returns": return_date(row.employee, row.to_date, rows)
				if not row.half_day and getdate(row.from_date) <= today
				else None,
				"route": ["Form", "Leave Application", row.name],
			}
			for row in items
		],
	}


def roster(workspace, options):
	from dinext_common.dinext_dashboard.providers.access import HubAccess

	members = team(actor())
	if not members:
		return
	rows = data.read(
		"Employee",
		["name", "employee_name", "designation", "company_email"],
		{"name": ["in", list(members)]},
		order_by="employee_name asc",
		limit=data.item_limit(options, 6),
	)
	photos = data.employee_photos(tuple(row.name for row in rows))
	chart = HubAccess().card_route("Page", "dinext-org-chart")
	return {
		"items": [
			{
				"label": row.employee_name,
				"photo": photos.get(row.name),
				"detail": " · ".join(filter(None, [row.designation, row.company_email])),
				"route": ["Form", "Employee", row.name],
			}
			for row in rows
			if frappe.has_permission("Employee", "read", doc=row.name)
		],
		"links": [{"label": _("Organization Chart"), "url": chart}] if chart else [],
	}


def team_training(workspace, options):
	members = team(actor())
	if not members or not frappe.db.exists("DocType", "Training Event Employee"):
		return
	if not frappe.has_permission("Training Event", "read"):
		return
	attendees = frappe.get_all(
		"Training Event Employee",
		filters={"parenttype": "Training Event", "employee": ["in", list(members)]},
		fields=["parent", "employee"],
	)
	filters = {
		"name": ["in", list({row.parent for row in attendees})],
		"event_status": "Scheduled",
		"start_time": [">=", now_datetime()],
	}
	events = (
		data.read(
			"Training Event",
			["name", "event_name", "start_time"],
			filters,
			order_by="start_time asc",
			limit=data.item_limit(options, 3),
		)
		if attendees
		else []
	)
	events = [event for event in events if frappe.has_permission("Training Event", "read", doc=event.name)]
	counts = Counter(row.parent for row in attendees)
	return {
		"items": [
			{
				"label": row.event_name,
				"start": row.start_time,
				"count": counts[row.name],
				"route": ["Form", "Training Event", row.name],
			}
			for row in events
		],
		"links": [
			list_link(
				"Training Schedule", "Training Event", {"name": ["in", [event.name for event in events]]}
			)
		]
		if events
		else [],
	}
