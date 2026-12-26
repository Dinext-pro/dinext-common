"""Initial chart levels for the portal team and employee widgets."""

from urllib.parse import urlencode

import frappe
from frappe import _

from dinext_common.portal.organization_chart import ORG_TYPES, names


def field(*, person_link=False):
	labels = (
		_("Companies", context="Organization Chart"),
		_("Branches", context="Organization Chart"),
		_("Departments", context="Organization Chart"),
		_("Employees", context="Organization Chart"),
	)
	control = {
		"fieldname": "node_types",
		"fieldtype": "MultiSelectList",
		"label": _("Chart Levels"),
		"placeholder": _("All Levels"),
		"default": list(ORG_TYPES),
		"options": [
			{"value": value, "label": frappe.utils.escape_html(label), "description": ""}
			for value, label in zip(ORG_TYPES, labels, strict=True)
		],
	}
	if person_link:
		control["description"] = _("Opening a person by name always includes employees.")
	return control


def selected(options):
	values = names(options.get("node_types", []))
	if values.difference(ORG_TYPES):
		frappe.throw(_("Invalid organization chart level."))
	return [key for key in ORG_TYPES if not values or key in values]


def team_url(route, options):
	levels = selected(options)
	if not route or levels == list(ORG_TYPES):
		return route
	return route + "?" + urlencode({"node_types": frappe.as_json(levels, indent=None)})


def person_items(items, options):
	"""Expose only the published navigation choice, never the widget's other settings."""
	data = {"items": items}
	if "node_types" in options:
		levels = selected(options)
		if "employee" not in levels:
			levels.append("employee")
		data["node_types"] = levels
	return data
