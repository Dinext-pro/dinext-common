"""Recent staffing changes from submitted HRMS documents."""

import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.model import get_permitted_fields
from frappe.utils import getdate

from dinext_common.dinext_dashboard.permissions import require
from dinext_common.portal import chart_levels, employee_events
from dinext_common.portal.access import readable_fields, selection, text
from dinext_common.portal.cabinets.data import item_limit
from dinext_common.portal.organization_chart import LABEL_SOURCES, Organization, readable_records

KIND = "portal_new_appointments"
SOURCES = {
	"Employee Promotion": ("promotion_date", "employee", "promotion_details", None),
	"Employee Transfer": ("transfer_date", "employee", "transfer_details", "new_employee_id"),
}
CHANGE_FIELDS = {"designation": "Designation", "department": "Department"}
DEFAULT_ITEMS = 5


def installed_sources():
	return {name: source for name, source in SOURCES.items() if frappe.db.exists("DocType", name, cache=True)}


def _choices(options, *, context=None):
	return [
		{"value": key, "label": frappe.utils.escape_html(_(label, context=context)), "description": ""}
		for key, label in options.items()
	]


def widget_type():
	from dinext_common.portal.cabinets.registry import field

	return {
		"label": _("New Appointments"),
		"load": f"{__name__}.load",
		"asset": employee_events.ASSET,
		"category": _("My Company"),
		"app": "dinext_common",
		"configure_role": "System Manager",
		"validate_settings": f"{__name__}.validate_settings",
		"fields": [
			field(
				"sources", "Appointment Sources", "MultiSelectList",
				options=_choices({name: name for name in installed_sources()}),
			),
			field(
				"change_fields", "Appointment Changes", "MultiSelectList",
				options=_choices(CHANGE_FIELDS, context="Organization Chart"),
			),
			field("days", "Days to Show", "Int", default=employee_events.DEFAULT_DAYS),
			field("items", "Number of Records", "Int", default=DEFAULT_ITEMS),
			chart_levels.field(person_link=True),
		],
	}


def validate_settings(previous, _config, change):
	try:
		values = json.loads(change.get("options") or "{}")
	except (TypeError, ValueError):
		values = None
	require(isinstance(values, dict) and values.keys() <= {"days", "items", "sources", "change_fields", "node_types"})
	options = {
		"days": employee_events.DEFAULT_DAYS,
		"items": DEFAULT_ITEMS,
		**json.loads(previous["options"]),
		**values,
	}
	if "node_types" in options:
		options["node_types"] = chart_levels.selected(options)
	if not employee_events.valid_period(options["days"]):
		frappe.throw(_("Choose a period from 1 to 366 days."))
	if type(options["items"]) is not int or not 1 <= options["items"] <= 50:
		frappe.throw(_("Choose a record limit from 1 to 50."))
	for key, supported in (("sources", SOURCES), ("change_fields", CHANGE_FIELDS)):
		ids = selection(options.get(key))
		require(ids is not None and set(ids) <= supported.keys())
		options[key] = ids
	return json.dumps(options, ensure_ascii=False)


def _source_events(doctype, source, people, dates, fields):
	date_field, employee_field, table_field, new_employee_field = source
	required = {date_field, employee_field}
	if new_employee_field:
		required.add(new_employee_field)
	if required - readable_fields(doctype):
		return
	meta = frappe.get_meta(doctype)
	table = meta.get_field(table_field)
	if not table or (table.permlevel and table.permlevel not in meta.get_permlevel_access()):
		return
	readable_changes = set(get_permitted_fields(
		table.options, parenttype=doctype, permission_type="read", ignore_virtual=True,
	))
	if {"fieldname", "current", "new"} - readable_changes:
		return
	for doc in readable_records(doctype, {"docstatus": 1, date_field: ["between", dates]}):
		employee = (new_employee_field and doc.get(new_employee_field)) or doc.get(employee_field)
		person = people.get(employee)
		if not person:
			continue
		changes = {
			row.fieldname: row.new
			for row in doc.get(table_field, [])
			if row.fieldname in fields and row.new and row.new != row.current
		}
		if changes:
			yield getdate(doc.get(date_field)), doc.name, person, changes


def _labels(events, fields):
	result = {}
	for field in fields:
		doctype, title, _parent = LABEL_SOURCES[field]
		names = {changes[field] for _, _, _, changes in events if field in changes}
		result[field] = {
			doc.name: text(doc.get(title)) for doc in readable_records(doctype, {"name": ["in", list(names)]})
		} if names else {}
	return result


def load(workspace, options):
	days = employee_events.period(options)
	if days is None:
		return None
	sources = installed_sources()
	if not sources:
		return None
	try:
		org = Organization()
	except frappe.PermissionError:
		return None
	scope = employee_events.team_scope(workspace)
	people = {
		key: person for key, person in org.by_employee.items() if scope is None or key in scope
	}
	selected = options.get("sources") or sources
	fields = tuple(field for field in CHANGE_FIELDS if field in (options.get("change_fields") or CHANGE_FIELDS))
	today = getdate()
	dates = (today - timedelta(days=days - 1), today)
	events = [
		event
		for doctype, source in sources.items()
		if people and doctype in selected
		for event in _source_events(doctype, source, people, dates, fields)
	]
	labels = _labels(events, fields)
	items = []
	limit = item_limit(options, DEFAULT_ITEMS)
	for day, _name, person, changes in sorted(events, key=lambda event: (event[0], event[1]), reverse=True):
		# The HR document already grants access to the recorded value.
		details = {field: labels[field].get(value) or text(value) for field, value in changes.items()}
		if not any(details.values()):
			continue
		items.append({
			"name": person.name, "key": person.key, "date": day.isoformat(),
			**details, **employee_events.person_photo(person),
		})
		if len(items) == limit:
			break
	return chart_levels.person_items(items, options)
