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


def link_multiselect(name, label, source, source_field, **values):
	if not frappe.db.exists("DocType", source, cache=True):
		return None
	df = frappe.get_meta(source).get_field(source_field)
	if df and df.fieldtype == "Link" and df.options:
		return field(name, label, "MultiSelectList", options=df.options, **values)


def widget_type(label, loader, *fields):
	return {"label": _(label), "load": LOADERS + loader, "asset": ASSET, "fields": [df for df in fields if df]}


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


def preset(title, kind, **settings):
	title = _(title)
	return {
		"title": title,
		"app": "dinext_common",
		"definition": {"kind": kind, "title": title, **settings},
	}


def move(page, key, x, y, width, height, **settings):
	"""Apply portal defaults to widgets contributed by installed providers."""
	return {
		"page": page,
		"action": "move",
		"id": key,
		"values": {"x": x, "y": y, "w": width, "h": height, **settings},
	}


def page(icon, role, widgets, *, catalog_defaults):
	role = role if frappe.db.exists("Role", role) else "System Manager"
	return {
		"workspace": {"module": "Dinext Portal", "icon": icon, "roles": [{"role": role}]},
		"widgets": widgets,
		"mobile_fit_content": True,
		"compact_default_gaps": True,
		"catalog_defaults": catalog_defaults,
	}


def provider():
	from dinext_common.portal import chart_levels, leave
	from dinext_common.portal.cabinets.data import current_employee
	from dinext_common.portal.employee_events import widget_types

	year = field("year", "Year", "Int")
	items = field("items", "Number of Records", "Int")
	ticket_filters = []
	if "helpdesk" in frappe.get_installed_apps() and frappe.db.exists("DocType", "HD Ticket"):
		ticket_filters = [
			link_multiselect(
				"statuses", "Statuses", "HD Ticket", "status", translation_context="Portal support ticket"
			),
			link_multiselect("priorities", "Priorities", "HD Ticket", "priority"),
		]
	calendar = field("calendar_view", "Saved Calendar", "Link", options="Calendar View")
	person = current_employee(frappe.session.user)
	config = leave.policy(person.company) if person else None
	states = config.states if config else ["Approved", "Open"]
	absence_fields = [
		link_multiselect("leave_types", "Absence Types", "Leave Application", "leave_type", legacy_option="leave_type"),
		field("leave_states", "Leave Application Statuses", "MultiSelectList",
			options=[{"value": name, "label": _(name)} for name in states],
			description=_("Leave blank to show agreed plans, submitted requests and approved leave.")),
		{**calendar, "description": _("Leave blank to open the default calendar.")},
	]
	energy_options = json.dumps({"weeks": 4})
	leave_options = json.dumps({"range": "weeks"})
	utilization_options = json.dumps({"months": 1})
	team_utilization_options = json.dumps({"months": 1, "items": 8, "show_chart": 1, "show_details": 1})
	workload_options = json.dumps(
		{
			"weeks": 4,
			"items": 6,
			"view": "heatmap",
			"only_overloaded": 0,
			"show_utilization": 1,
			"open_report": 1,
		}
	)
	return {
		# Apply the page layout after the domain apps supply their cards.
		"priority": 90,
		"patches": [
			move(CABINET, "cabinet-goal", 0, 2, 6, 9),
			move(
				CABINET,
				"cabinet-deadlines",
				6,
				2,
				6,
				9,
				auto_height=False,
				options=json.dumps({"days": 7, "items": 8}),
			),
			move(CABINET, "cabinet-utilization", 0, 11, 6, 10, options=utilization_options),
			move(CABINET, "cabinet-time", 6, 11, 6, 10),
			move(TEAM, "team-goals", 0, 14, 7, 13),
			move(TEAM, "team-utilization", 0, 45, 7, 13, options=team_utilization_options),
			move(
				TEAM,
				"team-time",
				7,
				45,
				5,
				13,
				options=json.dumps({"items": 10, "show_chart": 1, "show_details": 1}),
			),
			move(TEAM, "team-workload", 0, 58, 12, 10, auto_height=True, options=workload_options),
		],
		"presets": {
			"cabinet-payroll": preset(
				"Salary Slips", "portal_action", options=json.dumps({"action": "payroll"})
			),
			"team-approvals-link": preset(
				"My Approvals", "shortcut", target_type="URL", target="/app/my-approvals", view="List"
			),
			"team-calendar": preset(
				"Team Calendar", "portal_action", options=json.dumps({"action": "calendar"})
			),
		},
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
				*absence_fields,
			),
			"portal_training": widget_type(
				"Upcoming Training",
				"training",
				field("show_certificates", "Show Training Certificates", "Check", default=1),
			),
			"portal_requests": widget_type("My Requests", "helpdesk_tickets", items, *ticket_filters),
			"portal_team_leave": widget_type(
				"Team Leave",
				"team_leave",
				year,
				select("range", "Period", (("year", "Year"), ("weeks", "Four Weeks"))),
				None if config else field("plan_source", "Leave Plan DocType", "Link", options="DocType"),
				*absence_fields,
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
				"Team Today", "team_overview", items, field("days", "Days to Show", "Int", default=28),
				chart_levels.field(),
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
					tile("cabinet-profile", "portal_profile", 0, 0, 12, 2, auto_height=True),
					tile("cabinet-balance", "portal_balance", 0, 21, 6, 6, title="Remaining Leave"),
					tile("cabinet-earnings", "portal_earnings", 6, 21, 6, 8, title="Quarterly Earnings"),
					tile(
						"cabinet-leave",
						"shortcut",
						0,
						27,
						6,
						2,
						title="New Leave Application",
						target_type="DocType",
						target="Leave Application",
						view="New",
						accent="green",
						align="center",
						border="line",
						icon="arrow-right",
					),
					tile(
						"cabinet-training",
						"portal_training",
						0,
						29,
						6,
						5,
						title="Upcoming Training",
						background="cyan",
					),
					tile(
						"cabinet-requests",
						"portal_requests",
						6,
						29,
						6,
						9,
						title="My Requests",
						auto_height=True,
						options=json.dumps({"items": 15}),
					),
					tile("cabinet-events", "portal_my_events", 0, 34, 6, 9, title="My Calendar"),
					tile(
						"cabinet-energy",
						"portal_energy",
						0,
						43,
						6,
						7,
						title="Energy Points",
						options=energy_options,
					),
					tile("cabinet-achievements", "portal_achievements", 6, 43, 6, 9, title="My Achievements"),
				],
				catalog_defaults={
					"portal_energy": {"options": energy_options},
					"timesheets_personal_utilization": {"options": utilization_options},
				},
			),
			TEAM: page(
				"users",
				"Leave Approver",
				[
					tile("team-profile", "portal_profile", 0, 0, 12, 2, auto_height=True),
					tile(
						"team-directory",
						"portal_team_directory",
						0,
						2,
						7,
						12,
						title="Team Today",
						auto_height=True,
						options=json.dumps({"items": 6, "days": 28}),
					),
					tile(
						"team-approvals",
						"portal_approvals",
						7,
						2,
						5,
						8,
						title="Absence Approvals",
						auto_height=True,
						background="orange",
						options=json.dumps({"items": 7, "leave_only": 1}),
					),
					tile(
						"team-feedback",
						"portal_feedback",
						7,
						11,
						5,
						4,
						title="360° Feedback",
						background="cyan",
					),
					tile(
						"team-goals",
						"portal_goals",
						0,
						14,
						7,
						13,
						title="Team Goals",
						auto_height=True,
						options=json.dumps({"items": 5}),
					),
					tile(
						"team-training",
						"portal_team_training",
						7,
						15,
						5,
						13,
						title="Team Training",
						auto_height=True,
						options=json.dumps({"items": 8}),
					),
					tile(
						"team-leave",
						"portal_team_leave",
						0,
						35,
						12,
						10,
						title="Team Leave",
						options=leave_options,
					),
				],
				catalog_defaults={
					"portal_team_leave": {"options": leave_options},
					"team_workload": {"options": workload_options},
					"timesheets_team_utilization": {"options": team_utilization_options},
				},
			),
		},
	}
