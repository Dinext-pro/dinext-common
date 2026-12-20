"""Default Portal layouts. Site and personal settings are applied by the dashboard."""

import json

import frappe
from frappe import _

CABINET = "My Cabinet"
TEAM = "My Team"
ASSET = "dinext-portal-cabinets.bundle.js"
LOADERS = "dinext_common.portal.cabinets.widgets."


def field(name, label, fieldtype, **values):
	return {"fieldname": name, "label": _(label), "fieldtype": fieldtype, **values}


def select(name, label, values):
	return field(name, label, "Select", options=[{"value": key, "label": _(label)} for key, label in values])


def widget_type(label, loader, *fields):
	return {"label": _(label), "load": LOADERS + loader, "asset": ASSET, "fields": list(fields)}


def tile(key, kind, x, y, width, height, **settings):
	if settings.get("title"):
		settings["title"] = _(settings["title"])
	return {"id": key, "kind": kind, "x": x, "y": y, "w": width, "h": height, **settings}


def action(key, what, title, x):
	return tile(key, "portal_action", x, 2, 4, 2, title=title, options=json.dumps({"action": what}))


def shortcut(key, target_type, target, title, x, view="List"):
	return tile(key, "shortcut", x, 2, 4, 2, target_type=target_type, target=target, title=title, view=view)


def page(icon, role, widgets):
	role = role if frappe.db.exists("Role", role) else "System Manager"
	return {
		"workspace": {"module": "Dinext Portal", "icon": icon, "roles": [{"role": role}]},
		"widgets": widgets,
	}


def provider():
	from dinext_common.portal import staff_records
	from dinext_common.portal.employee_events import widget_types

	year = field("year", "Year", "Int")
	items = field("items", "Number of Records", "Int")
	calendar = field("calendar_view", "Saved Calendar", "Link", options="Calendar View")
	team_plan = (
		shortcut("team-plan", "URL", staff_records.path("leave", view="new"), "Add Leave Plan", 8)
		if staff_records.enabled()
		else shortcut("team-plan", "DocType", "Staff Leave Plan", "Add Leave Plan", 8, "New")
	)
	return {
		"types": {
			**widget_types(),
			"portal_profile": widget_type("Employee Profile", "personal_profile"),
			"portal_action": widget_type(
				"Cabinet Shortcut",
				"portal_action",
				select(
					"action",
					"Action",
					(
						("payroll", "Salary Slips"),
						("catalog", "Service Catalog"),
						("calendar", "Team Calendar"),
					),
				),
				field("catalog_workspace", "Service Catalog Workspace", "Link", options="Workspace"),
				calendar,
			),
			"portal_earnings": widget_type("Quarterly Earnings", "earnings", year),
			"portal_balance": widget_type(
				"Remaining Leave",
				"leave_balance",
				year,
				field("leave_type", "Leave Type", "Link", options="Leave Type"),
				calendar,
			),
			"portal_training": widget_type("Upcoming Training", "training"),
			"portal_requests": widget_type("My Requests", "helpdesk_tickets", items),
			"portal_team_leave": widget_type(
				"Team Leave",
				"team_leave",
				year,
				select("range", "Period", (("year", "Year"), ("weeks", "Four Weeks"))),
				field("plan_source", "Leave Plan DocType", "Link", options="DocType"),
				calendar,
			),
			"portal_approvals": widget_type("Awaiting Decision", "pending_approvals", items),
			"portal_goals": widget_type("Team Goals", "team_goals", items),
			"portal_feedback": widget_type("360° Feedback", "feedback"),
		},
		"pages": {
			CABINET: page(
				"user",
				"Employee",
				[
					tile("cabinet-profile", "portal_profile", 0, 0, 12, 2),
					shortcut("cabinet-leave", "DocType", "Leave Application", "New Leave Application", 0, "New"),
					action("cabinet-payroll", "payroll", "Salary Slips", 4),
					action("cabinet-catalog", "catalog", "Service Catalog", 8),
					tile("cabinet-earnings", "portal_earnings", 0, 4, 7, 12, title="Quarterly Earnings"),
					tile("cabinet-balance", "portal_balance", 7, 4, 5, 6, title="Remaining Leave"),
					tile("cabinet-training", "portal_training", 7, 10, 5, 6, title="Upcoming Training"),
					tile("cabinet-requests", "portal_requests", 0, 16, 12, 8, title="My Requests"),
				],
			),
			TEAM: page(
				"users",
				"Leave Approver",
				[
					tile("team-profile", "portal_profile", 0, 0, 12, 2),
					shortcut("team-approvals-link", "URL", "/app/my-approvals", "My Approvals", 0),
					action("team-calendar", "calendar", "Team Calendar", 4),
					team_plan,
					tile("team-leave", "portal_team_leave", 0, 4, 8, 16, title="Team Leave"),
					tile("team-approvals", "portal_approvals", 8, 4, 4, 8, title="Awaiting Decision"),
					tile("team-goals", "portal_goals", 8, 12, 4, 8, title="Team Goals"),
					tile("team-feedback", "portal_feedback", 0, 20, 12, 6, title="360° Feedback"),
				],
			),
		},
	}
