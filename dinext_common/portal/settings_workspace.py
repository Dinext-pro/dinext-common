"""Settings navigation for Portal. Dashboard checks each target as the current user."""

import frappe
from frappe import _

from dinext_common.portal.cabinets.registry import CABINET, TEAM

PORTAL = "Corporate Portal"
PARENT = "Settings"
MANAGERS = ("System Manager", "Workspace Manager")
METRICS = ("Desk Collection Status", "Desk Visitors Today", "Desk Visitors Last Seven Days")


def card(section, kind, target, icon, *, role=None):
	return {
		"section": section,
		"label": target,
		"element_type": kind,
		"target": target,
		"icon": icon,
		"enabled": 1,
		"required_role": role,
	}


def sections():
	items = [
		card("Cabinets", "Workspace", CABINET, "user"),
		card("Cabinets", "Workspace", TEAM, "users"),
		card("Employees", "DocType", "Dinext Organization Chart Settings", "organization"),
		card("Employees", "Page", "dinext-org-chart", "organization"),
	]
	items[-1]["label"] = "Organization Chart"
	optional = (
		("Employee Events", "DocType", "Portal Employee Event Settings", "calendar"),
		("Search", "DocType", "Global Search Settings", "search"),
		("Search", "DocType", "Fuzzy Search Settings", "search"),
		("Analytics", "DocType", "Desk Attendance Settings", "setting"),
		("Reports", "Report", "Desk Attendance", "chart"),
		("Reports", "Report", "Workspace Popularity", "chart"),
	)
	for section, kind, target, icon in optional:
		if frappe.db.exists(kind, target):
			role = None if section == "Search" else "System Manager"
			items.append(card(section, kind, target, icon, role=role))
	return items


def controls():
	# Restrict even the shared editor to metrics that this user can actually read.
	widgets = []
	if "System Manager" in frappe.get_roles():
		for index, name in enumerate(METRICS):
			if frappe.db.exists("Number Card", name):
				widgets.append({
					"id": "portal-stat-" + str(index),
					"kind": "number_card",
					"target": name,
					"roles": ["System Manager"],
					"x": index * 4, "y": 0, "w": 4, "h": 3,
				})
	if "Workspace Manager" in frappe.get_roles():
		widgets.append({
			"id": "portal-cabinet-editors",
			"kind": "card",
			"title": _("Shared Cabinet Layouts"),
			"links": "\n".join(
				f"URL|/app/{frappe.scrub(name).replace('_', '-')}?edit_dashboard=1|{_(name)}"
				for name in (CABINET, TEAM)
				if frappe.has_permission("Workspace", "write", doc=name)
			),
			"w": 4,
		})
	return widgets


def provider():
	return {
		"pages": {
			PORTAL: {
				"workspace": {
					"module": "Dinext Portal",
					"parent_page": PARENT,
					"icon": "organization",
					"roles": [{"role": role} for role in MANAGERS],
				},
				"widgets": controls(),
			},
		},
		"sources": {
			PARENT: {"items": [card("Workspaces", "Workspace", PORTAL, "organization")]},
			PORTAL: {"items": sections()},
		},
	}
