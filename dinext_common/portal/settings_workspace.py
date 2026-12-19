"""Portal settings and attendance charts for the current Desk user."""

import json

import frappe
from frappe import _
from frappe.desk.query_report import run

from dinext_common.dinext_dashboard.providers.access import HubAccess
from dinext_common.dinext_dashboard.providers.navigation import card_id, stable
from dinext_common.portal.cabinets.registry import CABINET, TEAM
from dinext_common.portal.company_workspace import WORKSPACE as COMPANY

PORTAL = "Corporate Portal"
PARENT = "Settings"
MANAGERS = ("System Manager", "Workspace Manager")
ANALYTICS = "Analytics"
CHART_KIND = "portal_attendance_chart"
METRICS = (
	("Desk Collection Status", "Shows whether visit collection is active for the selected workspaces."),
	("Desk Visitors Today", "Unique users who visited a tracked workspace today."),
	("Desk Visitors Last Seven Days", "Unique users who visited a tracked workspace in the last seven days."),
)
REPORTS = {
	"Desk Attendance": "Daily unique visitors in tracked workspaces over the last seven days.",
	"Workspace Popularity": "Visits and unique visitors by workspace over the last seven days.",
}


def card(section, kind, target, icon, description, *, role=None, label=None):
	return {
		"section": section,
		"label": label or target,
		"description": description,
		"element_type": kind,
		"target": target,
		"icon": icon,
		"enabled": 1,
		"required_role": role,
	}


def sections():
	items = [
		card("Cabinets", "Workspace", CABINET, "customer", "Your requests, approvals, earnings and training."),
		card("Cabinets", "Workspace", TEAM, "users", "Team leave, requests and goals."),
		card("Cabinets", "Workspace", COMPANY, "organization", "Company news, colleague events and the organization chart."),
		card(
			"Employees", "DocType", "Dinext Organization Chart Settings", "organization",
			"Configure the directory sources, visible fields and employee access.",
		),
		card(
			"Employees", "Page", "dinext-org-chart", "organization",
			"Browse teams and find employees in the organization directory.", label="Organization Chart",
		),
	]
	if frappe.db.exists("DocType", "Desk Attendance Settings"):
		items.insert(0, card(
			ANALYTICS, "DocType", "Desk Attendance Settings", "setting",
			"Choose tracked workspaces, the time zone and retention period.",
			role="System Manager",
		))
	search = (
		("Global Search Settings", "Choose which document types appear in Desk search."),
		("Fuzzy Search Settings", "Configure language profiles and providers for fuzzy matching."),
	)
	for target, description in search:
		if frappe.db.exists("DocType", target):
			items.append(card("Search", "DocType", target, "search", description))
	return items


def controls():
	if "System Manager" not in frappe.get_roles():
		return []
	parent = "section-" + stable(PORTAL, ANALYTICS)
	widgets = []
	for index, (name, description) in enumerate(METRICS):
		if frappe.db.exists("Number Card", name):
			widgets.append({
				"id": f"portal-stat-{index}", "kind": "number_card", "target": name,
				"parent": parent, "description": _(description), "roles": ["System Manager"],
				"x": index * 4, "y": 0, "w": 4, "h": 5,
			})
	y = 5 if widgets else 0
	reports = [(report, description) for report, description in REPORTS.items() if frappe.db.exists("Report", report)]
	for index, (report, description) in enumerate(reports):
		width = 12 // len(reports)
		widgets.append({
			"id": "portal-chart-" + frappe.scrub(report), "kind": CHART_KIND, "parent": parent,
			"title": _(report), "description": _(description), "options": json.dumps({"report": report}),
			"roles": ["System Manager"], "x": index * width, "y": y, "w": width, "h": 10,
		})
	return widgets


def load_chart(workspace, options):
	name = options.get("report")
	if not isinstance(name, str) or name not in REPORTS or "System Manager" not in frappe.get_roles():
		return None
	if not frappe.db.exists("Report", name):
		return None
	report = frappe.get_cached_doc("Report", name)
	if (
		report.module != "Dinext Portal" or report.ref_doctype != "Desk Workspace Visit"
		or report.is_standard != "Yes" or report.report_type != "Script Report"
	):
		return None
	route = HubAccess().card_route("Report", name)
	if not route:
		return None
	result = run(name, filters={}, ignore_prepared_report=True, are_default_filters=False)
	return {"chart": result.get("chart"), "report_route": route}


def provider():
	items = sections()
	widgets = controls()
	settings = next((item for item in items if item["section"] == ANALYTICS), None)
	charts = [row for row in widgets if row["kind"] == CHART_KIND]
	patches = [
		{
			"page": PORTAL, "action": "update", "id": card_id(PORTAL, settings),
			"values": {"w": 12, "h": 3},
		}
	] if settings else []
	types = {
		CHART_KIND: {
			"label": _("Desk report chart"),
			"roles": ["System Manager"],
			"load": __name__ + ".load_chart",
			"asset": "dinext-portal-attendance-charts.bundle.js",
			"fields": [{
				"fieldname": "report", "fieldtype": "Select", "label": _("Report"), "reqd": 1,
				"options": [
					{"value": name, "label": _(name)}
					for name in REPORTS if frappe.db.exists("Report", name)
				],
			}],
		},
	} if charts else {}
	return {
		"patches": patches,
		"types": types,
		"pages": {
			PORTAL: {
				"workspace": {
					"module": "Dinext Portal",
					"parent_page": PARENT,
					"icon": "organization",
					"roles": [{"role": role} for role in MANAGERS],
				},
				"widgets": widgets,
			},
		},
		"sources": {
			PARENT: {"items": [card(
				"Workspaces", "Workspace", PORTAL, "organization",
				"Manage cabinets, the employee directory, search and Desk analytics.",
			)]},
			PORTAL: {
				"items": items,
				"sections": [{"section": ANALYTICS, "card_columns": 12}] if settings or widgets else [],
			},
		},
	}
