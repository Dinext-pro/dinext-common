"""Assemble each Portal widget from authorized records and standard Desk routes."""

from collections import Counter
from datetime import date

import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime

from dinext_common.dinext_dashboard.providers.access import HubAccess
from dinext_common.portal.access import selection
from dinext_common.portal.cabinets import data


def actor():
	return data.current_employee(frappe.session.user)


def team(employee):
	return data.team_members(frappe.session.user, employee.name) if employee else {}


def route(label, parts, filters=None):
	return {"label": _(label), "parts": parts, "filters": filters or {}}


def list_link(label, doctype, filters=None):
	if frappe.db.exists("DocType", doctype) and frappe.has_permission(doctype, "read"):
		return route(label, ["List", doctype], filters)


def url_link(label, url):
	return {"label": _(label), "url": url}


def personal_profile(workspace, options):
	employee = actor()
	return (
		{
			"name": employee.employee_name,
			"employee": employee.name if frappe.has_permission("Employee", "read", doc=employee.name) else None,
			"details": [employee.designation, employee.department, employee.company],
			"photo": data.employee_photos((employee.name,)).get(employee.name) if employee.image else None,
		}
		if employee
		else {"unavailable": "profile"}
	)


def portal_action(workspace, options):
	employee = actor()
	if not employee:
		return {"unavailable": "profile"}
	match options.get("action"):
		case "payroll":
			link = list_link("Salary Slips", "Salary Slip", {"employee": employee.name, "docstatus": 1})
		case "catalog":
			name = options.get("catalog_workspace")
			target = HubAccess().card_route("Workspace", name) if name else None
			link = url_link("Service Catalog", target) if target else None
		case "calendar":
			members = team(employee)
			link = (
				calendar_link(
					"Team Calendar",
					"Leave Application",
					options.get("calendar_view"),
					{"employee": ["in", list(members)], "status": "Approved"},
				)
				if members
				else None
			)
		case _:
			link = None
	return {"link": link}


def earnings(workspace, options):
	employee = actor()
	if not employee:
		return {"unavailable": "profile"}
	year = data.year_option(options)
	filters = {
		"employee": employee.name,
		"docstatus": 1,
		"start_date": ["between", [f"{year}-01-01", f"{year}-12-31"]],
	}
	rows = data.read("Salary Slip", ["start_date", "gross_pay", "currency"], filters)
	return {
		"year": year,
		"currencies": data.quarter_totals(rows),
		"links": [
			list_link("Salary Slips", "Salary Slip", filters),
		],
	}


def calendar_link(label, doctype, calendar_view=None, filters=None, *, fallback_view=None):
	if not frappe.db.exists("DocType", doctype) or not frappe.has_permission(doctype, "read"):
		return None
	parts = ["List", doctype, "Calendar"]
	if (
		calendar_view
		and calendar_view != "default"
		and frappe.db.get_value("Calendar View", calendar_view, "reference_doctype") == doctype
		and frappe.has_permission("Calendar View", "read", doc=calendar_view)
	):
		parts.append(calendar_view)
	elif fallback_view:
		parts.append(fallback_view)
	return route(label, parts, filters)


def leave_balance(workspace, options):
	employee = actor()
	if not employee:
		return {"unavailable": "profile"}
	if "hrms" not in frappe.get_installed_apps():
		return {"unavailable": "source"}
	from hrms.hr.doctype.leave_application.leave_application import get_leave_details

	year = data.year_option(options)
	today = getdate()
	as_of = min(max(today, date(year, 1, 1)), date(year, 12, 31))
	allocations = get_leave_details(employee.name, as_of)["leave_allocation"]
	selected = options.get("leave_type")
	leave = (
		data.read(
			"Leave Application",
			["name", "from_date", "to_date"],
			{
				"employee": employee.name,
				"status": "Approved",
				"docstatus": 1,
				"from_date": ["between", [max(today, date(year, 1, 1)), date(year, 12, 31)]],
				**({"leave_type": selected} if selected else {}),
			},
			order_by="from_date asc",
			limit=1,
		)
		if year >= today.year
		else []
	)
	return {
		"year": year,
		"workspace": workspace,
		"upcoming": leave[0] if leave else None,
		"balances": [
			{"label": _(name), "days": row.get("remaining_leaves")}
			for name, row in sorted(allocations.items())
			if not selected or name == selected
		],
		"links": [
			list_link("Leave History", "Leave Application", {"employee": employee.name}),
			calendar_link(
				"Leave Calendar",
				"Leave Application",
				options.get("calendar_view"),
				{"employee": employee.name},
			),
		],
	}


def training(workspace, options):
	from dinext_common.portal import staff_records

	employee = actor()
	if not employee:
		return {"unavailable": "profile"}
	events = []
	if frappe.db.exists("DocType", "Training Event Employee"):
		assignments = frappe.get_all(
			"Training Event Employee",
			filters={"parenttype": "Training Event", "employee": employee.name},
			pluck="parent",
		)
		if assignments:
			events = data.read(
				"Training Event",
				["name", "event_name", "start_time"],
				{
					"name": ["in", assignments],
					"event_status": "Scheduled",
					"start_time": [">=", now_datetime()],
				},
				order_by="start_time asc",
				limit=1,
			)
	return {
		"event": (
			{
				"label": events[0].event_name,
				"starts_at": events[0].start_time,
				"route": ["Form", "Training Event", events[0].name],
			}
			if events
			else None
		),
		"links": [
			list_link("Training Schedule", "Training Event", {"event_status": "Scheduled"}),
			list_link("Completed Training", "Training Event", {"event_status": "Completed"}),
		],
		"certificate_employee": (
			employee.name if staff_records.enabled() and cint(options.get("show_certificates", 1)) else None
		),
	}


def helpdesk_tickets(workspace, options):
	if not actor():
		return {"unavailable": "profile"}
	if "helpdesk" not in frappe.get_installed_apps() or not frappe.db.exists("DocType", "HD Ticket"):
		return {"unavailable": "helpdesk"}
	filters = {"raised_by": frappe.session.user}
	for key, column in (("statuses", "status"), ("priorities", "priority")):
		values = selection(options.get(key))
		if values is None:
			return {"unavailable": "source"}
		if values:
			filters[column] = ["in", values]
	rows = data.read(
		"HD Ticket",
		["name", "subject", "status", "creation"],
		filters,
		order_by="creation desc, name desc",
		limit=0,
	)
	links = [url_link("All Requests", "/helpdesk/my-tickets")]
	from helpdesk.utils import is_agent

	if is_agent():
		links.append(url_link("Service Queue", "/helpdesk/tickets"))
	counts = Counter(row.status for row in rows)
	colors = {}
	if counts:
		colors = {
			row.name: row.color
			for row in data.read("HD Ticket Status", ["name", "color"], {"name": ["in", list(counts)]})
		}
	groups = [
		{
			"value": status,
			"label": _(status, context="Portal support ticket"),
			"count": count,
			"color": colors.get(status),
		}
		for status, count in counts.items()
	]
	# Keep the count map available to Desk sessions with the previous bundle.
	localized_counts = Counter()
	for group in groups:
		localized_counts[group["label"]] += group["count"]
	active = options.get("active_status")
	if not isinstance(active, str) or active not in counts:
		active = None
	visible = [row for row in rows if row.status == active] if active else rows
	return {
		"workspace": workspace,
		"active_status": active,
		"statuses": dict(localized_counts),
		"status_groups": groups,
		"items": [
			{
				"label": row.subject,
				"status": _(row.status, context="Portal support ticket"),
				"color": colors.get(row.status),
				"creation": row.creation,
				"name": row.name,
			}
			for row in visible[:data.item_limit(options, 3)]
		],
		"links": links,
	}


def team_leave(workspace, options):
	from dinext_common.portal import staff_records

	employee = actor()
	if not employee:
		return {"unavailable": "profile"}
	mode, first, last = data.timeline_window(options)
	members = team(employee)
	plan_source = options.get("plan_source")
	plan = data.plan_type(plan_source)
	filters = {"employee": ["in", list(members)]}
	event_calendar = staff_records.enabled() and plan_source in (None, "", "Event")
	return {
		"workspace": workspace,
		"mode": mode,
		"first": first.isoformat(),
		"last": last.isoformat(),
		"rows": data.leave_rows(members, first, last, plan_source) if members else [],
		"calendar_employees": list(members) if event_calendar else [],
		"schedule_link": calendar_link(
			"Annual Leave Schedule",
			"Leave Application",
			options.get("calendar_view"),
			filters,
			fallback_view="default",
		) if event_calendar and members else None,
		"links": [
			calendar_link("Planned Leave Calendar", plan.name, options.get("calendar_view"), filters),
			route("Annual Leave Schedule", ["List", plan.name, "Gantt"], filters)
			if frappe.has_permission(plan.name, "read") else None,
		] if plan and members and not event_calendar else [],
	}


def team_goals(workspace, options):
	employee = actor()
	if not employee:
		return {"unavailable": "profile"}
	members = team(employee)
	items, filters = data.goal_summary(members, data.item_limit(options, 5))
	return {
		"items": items,
		"links": [
			list_link("All Goals", data.goal_doctype(), filters) if filters else None,
			list_link("Employee Appraisals", "Appraisal", {"employee": ["in", list(members)]}) if members else None,
		],
	}


def feedback(workspace, options):
	employee = actor()
	if not employee:
		return {"unavailable": "profile"}
	filters = {"reviewer": employee.name, "docstatus": 0}
	rows = data.read("Employee Performance Feedback", ["name"], filters)
	return {
		"count": len(rows),
		"links": [list_link("Open Feedback Queue", "Employee Performance Feedback", filters)],
	}


def pending_approvals(workspace, options):
	"""Support workers that still hold the previous dashboard registry during an upgrade."""
	from dinext_common.portal.cabinets.insights import decisions

	return decisions(workspace, options)
