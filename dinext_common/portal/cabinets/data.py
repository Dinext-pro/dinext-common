"""Read cabinet data under the current Desk user's permissions."""

from collections import defaultdict
from datetime import date

import frappe
from frappe.utils import add_days, cint, flt, getdate
from frappe.utils.caching import request_cache

from dinext_common.permission_checks import quiet_permission_checks
from dinext_common.portal.organization_chart import safe_photo


def read(doctype, fields, filters, *, order_by="name asc", limit=0):
	if not frappe.db.exists("DocType", doctype) or not frappe.has_permission(doctype, "read"):
		return []
	try:
		return frappe.get_list(
			doctype,
			fields=fields,
			filters=filters,
			order_by=order_by,
			limit_page_length=limit,
		)
	except frappe.PermissionError:
		return []


@request_cache
def employee_photos(employees):
	if not employees:
		return {}
	photos = {}
	for employee in read("Employee", ["name", "image"], {"name": ["in", employees]}):
		if not employee.image:
			continue
		with quiet_permission_checks():
			if frappe.has_permission("Employee", "read", doc=employee.name):
				if photo := safe_photo(employee.image):
					photos[employee.name] = photo
	return photos


@request_cache
def current_employee(user):
	if not frappe.db.exists("DocType", "Employee"):
		return None
	return frappe.db.get_value(
		"Employee",
		{"user_id": user, "status": "Active"},
		["name", "employee_name", "department", "designation", "company", "image"],
		as_dict=True,
	)


@request_cache
def team_members(user, manager):
	"""Walk the reporting links, then read active descendants with the viewer's permissions."""
	seen = {manager}
	parents = [manager]
	while parents:
		children = frappe.get_all("Employee", filters={"reports_to": ["in", parents]}, pluck="name")
		parents = sorted(set(children) - seen)
		seen.update(parents)

	descendants = sorted(seen - {manager})
	if not descendants:
		return {}
	return {
		row.name: row
		for row in read(
			"Employee",
			["name", "employee_name", "user_id"],
			{"name": ["in", descendants], "status": "Active"},
		)
	}


def year_option(options):
	year = cint(options.get("year")) or getdate().year
	if 1900 <= year <= 2100:
		return year
	return getdate().year


def item_limit(options, default):
	return min(50, max(1, cint(options.get("items")) or default))


def quarter_totals(slips):
	totals = defaultdict(lambda: [0.0] * 4)
	for slip in slips:
		if slip.currency and slip.start_date:
			totals[slip.currency][(getdate(slip.start_date).month - 1) // 3] += flt(slip.gross_pay)
	return [{"currency": currency, "amounts": totals[currency]} for currency in sorted(totals)]


def timeline_window(options):
	if options.get("range") != "weeks":
		year = year_option(options)
		return "year", date(year, 1, 1), date(year, 12, 31)
	try:
		day = getdate(options.get("start"))
	except (TypeError, ValueError, frappe.ValidationError):
		day = getdate()
	if not 1900 <= day.year <= 2100:
		day = getdate()
	first = add_days(day, -day.weekday())
	return "weeks", first, add_days(first, 27)


def plan_type(name=None):
	if not name or not frappe.db.exists("DocType", name):
		return None
	meta = frappe.get_meta(name)
	employee = meta.get_field("employee")
	dates = [meta.get_field(field) for field in ("from_date", "to_date")]
	if (
		employee
		and employee.fieldtype == "Link"
		and employee.options == "Employee"
		and all(field and field.fieldtype == "Date" for field in dates)
	):
		return meta


def leave_rows(members, first, last, configured_plan=None, *, settings=None):
	from dinext_common.boot import workflow_state_styles
	from dinext_common.portal import staff_records
	from dinext_common.portal.cabinets import absences

	clauses = {
		"employee": ["in", list(members)],
		"from_date": ["<=", last],
		"to_date": [">=", first],
	}
	fields = ["name", "employee", "from_date", "to_date"]
	config = settings.config if settings else None
	filters = settings.filters if settings else {"status": "Approved", "docstatus": 1}
	applications = read("Leave Application", absences.application_fields(config), {**clauses, **filters})
	leave_ids = {row.name for row in applications}
	periods = {employee: [] for employee in members}
	# Read the current styles in one batch, including changes made since Desk boot.
	styles = workflow_state_styles() if config and applications else {}
	for row in applications:
		kind = "approved" if not row.status or row.status == "Approved" else "planned"
		if config and kind == "planned" and row.get(config.field) in config.decisions:
			kind = "pending"
		item = period(row, kind, "Leave Application")
		if row.status:
			item["stage"] = absences.stage(row, config)
		if config and (state := row.get(config.field)):
			item["workflow_state"] = state
			item["workflow_style"] = styles.get(state)
		periods[row.employee].append(item)
	native = [] if config else staff_records.leave_periods(members, first, last, configured=configured_plan)
	if native is not None:
		for row in native:
			if row.source_leave not in leave_ids:
				periods[row.employee].append(period(row, "approved" if row.docstatus == 1 else "planned"))
	elif meta := plan_type(configured_plan):
		source = meta.get_field("source_leave")
		link = bool(source and source.fieldtype == "Link" and source.options == "Leave Application")
		plan_fields = [*fields, "source_leave"] if link else fields
		for row in read(meta.name, plan_fields, {**clauses, "docstatus": ["<", 2]}):
			if row.get("source_leave") not in leave_ids:
				periods[row.employee].append(period(row, "planned", meta.name))
	photos = employee_photos(tuple(sorted(key for key, rows in periods.items() if rows)))
	return [
		{
			"label": member.employee_name,
			"photo": photos.get(key),
			"periods": sorted(periods[key], key=lambda row: row["from_date"]),
		}
		for key, member in sorted(members.items(), key=lambda entry: (entry[1].employee_name or "", entry[0]))
		if periods[key]
	]


def period(row, kind, doctype=None):
	return {
		"from_date": getdate(row.from_date).isoformat(),
		"to_date": getdate(row.to_date).isoformat(),
		"kind": kind,
		**({"route": ["Form", doctype, row.name]} if doctype else {"record": row.name}),
	}


def goal_doctype():
	return "Dinext Goal" if frappe.db.exists("DocType", "Dinext Goal") else "Goal"


def goal_summary(members, limit):
	doctype = goal_doctype()
	if not members or not frappe.db.exists("DocType", doctype):
		return [], None
	meta = frappe.get_meta(doctype)
	owner = meta.get_field("goal_owner")
	employee = meta.get_field("employee")
	if owner and owner.fieldtype == "Link" and owner.options == "User":
		key, label = "goal_owner", "subject"
		values = {member.user_id: name for name, member in members.items() if member.user_id}
	elif employee and employee.fieldtype == "Link" and employee.options == "Employee":
		key, label = "employee", "goal_name"
		values = {name: name for name in members}
	else:
		return [], None
	if not values or not meta.has_field(label) or not meta.has_field("progress"):
		return [], None
	filters = {key: ["in", list(values)]}
	rows = read(doctype, ["name", key, label, "progress"], filters, order_by="modified desc", limit=limit)
	goals = [(row, values.get(row.get(key))) for row in rows]
	photos = employee_photos(tuple(sorted({employee for _, employee in goals if employee})))
	items = [
		{
			"label": row.get(label) or row.name,
			"employee": members[employee].employee_name if employee else None,
			"photo": photos.get(employee),
			"progress": min(100, max(0, flt(row.progress))),
			"route": ["Form", doctype, row.name],
		}
		for row, employee in goals
	]
	return items, filters
