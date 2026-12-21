"""Default Portal layouts. Site and personal settings are applied by the dashboard."""

import json

import frappe
from frappe import _

INSIGHTS_VERSION = 1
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


def insight(label, loader, *fields):
	return {
		**widget_type(label, loader, *fields),
		"load": "dinext_common.portal.cabinets.insights." + loader,
		"app": "dinext_common",
		"category": _("Corporate Portal"),
	}


def action(key, what, title, x):
	return tile(key, "portal_action", x, 0, 3, 2, title=title, options=json.dumps({"action": what}))


def shortcut(key, target_type, target, title, x, view="List"):
	return tile(key, "shortcut", x, 0, 3, 2, target_type=target_type, target=target, title=title, view=view)


def move(page, key, x, y, width, height):
	"""Only position optional widgets contributed by installed providers."""
	return {
		"page": page,
		"action": "move",
		"id": key,
		"values": {"x": x, "y": y, "w": width, "h": height},
	}


def page(icon, role, widgets):
	role = role if frappe.db.exists("Role", role) else "System Manager"
	return {
		"workspace": {"module": "Dinext Portal", "icon": icon, "roles": [{"role": role}]},
		"widgets": widgets,
		"mobile_fit_content": True,
		"fit_default_rows": True,
	}


def provider():
	from dinext_common.portal.employee_events import widget_types

	year = field("year", "Year", "Int")
	items = field("items", "Number of Records", "Int")
	calendar = field("calendar_view", "Saved Calendar", "Link", options="Calendar View")
	return {
		# Apply the page layout after the domain apps supply their cards.
		"priority": 90,
		"patches": [
			move(CABINET, "cabinet-goal", 0, 2, 4, 7),
			move(CABINET, "cabinet-deadlines", 4, 2, 4, 7),
			move(CABINET, "cabinet-utilization", 0, 9, 6, 13),
			move(CABINET, "cabinet-time", 6, 9, 6, 8),
			move(TEAM, "team-goals", 0, 14, 7, 10),
			move(TEAM, "team-utilization", 0, 35, 7, 13),
			move(TEAM, "team-time", 7, 35, 5, 13),
			move(TEAM, "team-workload", 0, 48, 12, 14),
		],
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
			"portal_training": widget_type(
				"Upcoming Training", "training",
				field("show_certificates", "Show Training Certificates", "Check", default=1),
			),
			"portal_requests": widget_type("My Requests", "helpdesk_tickets", items),
			"portal_team_leave": widget_type(
				"Team Leave",
				"team_leave",
				year,
				select("range", "Period", (("year", "Year"), ("weeks", "Four Weeks"))),
				field("plan_source", "Leave Plan DocType", "Link", options="DocType"),
				calendar,
			),
			"portal_approvals": insight(
				"Awaiting Decision",
				"decisions",
				items,
				field("leave_only", "Only Leave Applications", "Check"),
			),
			"portal_energy": insight(
				"Energy Points", "energy", field("weeks", "Weeks to Show", "Int", default=8)
			),
			"portal_achievements": insight("My Achievements", "achievements", items),
			"portal_team_directory": insight(
				"Team Today", "team_overview", items, field("days", "Days to Show", "Int", default=28)
			),
			"portal_team_training": insight("Team Training", "team_training", items),
			"portal_goals": widget_type("Team Goals", "team_goals", items),
			"portal_feedback": widget_type("360° Feedback", "feedback"),
		},
		"pages": {
			CABINET: page(
				"user",
				"Employee",
				[
					tile("cabinet-profile", "portal_profile", 0, 0, 6, 2),
					shortcut(
						"cabinet-leave", "DocType", "Leave Application", "New Leave Application", 6, "New"
					),
					action("cabinet-payroll", "payroll", "Salary Slips", 9),
					tile("cabinet-energy", "portal_energy", 8, 2, 4, 7, title="Energy Points"),
					tile("cabinet-training", "portal_training", 6, 17, 6, 5, title="Upcoming Training"),
					tile("cabinet-events", "portal_my_events", 0, 22, 4, 9, title="My Calendar"),
					tile("cabinet-requests", "portal_requests", 4, 22, 4, 9, title="My Requests"),
					tile("cabinet-achievements", "portal_achievements", 8, 22, 4, 9, title="My Achievements"),
					tile("cabinet-balance", "portal_balance", 0, 31, 6, 9, title="Remaining Leave"),
					tile("cabinet-earnings", "portal_earnings", 6, 31, 6, 9, title="Quarterly Earnings"),
				],
			),
			TEAM: page(
				"users",
				"Leave Approver",
				[
					tile("team-profile", "portal_profile", 0, 0, 6, 2),
					shortcut("team-approvals-link", "URL", "/app/my-approvals", "My Approvals", 6),
					action("team-calendar", "calendar", "Team Calendar", 9),
					tile(
						"team-directory",
						"portal_team_directory",
						0,
						2,
						7,
						12,
						title="Team Today",
						options=json.dumps({"items": 6}),
					),
					tile(
						"team-approvals",
						"portal_approvals",
						7,
						2,
						5,
						8,
						title="Absence Approvals",
						options=json.dumps({"leave_only": 1}),
					),
					tile("team-feedback", "portal_feedback", 7, 10, 5, 4, title="360° Feedback"),
					tile("team-goals", "portal_goals", 0, 14, 7, 10, title="Team Goals"),
					tile("team-training", "portal_team_training", 7, 14, 5, 10, title="Team Training"),
					tile(
						"team-leave",
						"portal_team_leave",
						0,
						24,
						12,
						11,
						title="Team Leave",
						options=json.dumps({"range": "weeks"}),
					),
				],
			),
		},
	}
