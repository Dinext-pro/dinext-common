"""Common filters and permission-checked native navigation for both leave widgets."""

import frappe
from frappe import _
from frappe.desk.query_report import get_report_doc

from dinext_common.portal import leave
from dinext_common.portal.access import selection

REPORT = "Employee Leave Balance Summary"


def settings(company, options):
	config = leave.policy(company) if company else None
	types = options.get("leave_types")
	if types is None and options.get("leave_type"):
		types = [options["leave_type"]]
	types = selection(types)
	states = selection(options.get("leave_states"))
	if types is None or states is None:
		raise frappe.ValidationError(_("Select valid absence types and statuses."))
	filters = {}
	if company:
		filters["company"] = company
	if types:
		filters["leave_type"] = ["in", types]
	if config:
		filters["status"] = ["in", ["Open", "Approved"]]
		# Keep earlier posted applications, including those with a blank or legacy stage.
		hidden = [state for state in config.states if state not in config.visible]
		if states:
			filters[config.field] = ["in", states]
		elif hidden:
			filters[config.field] = ["not in", hidden]
	elif company:
		filters["status"] = ["in", states or ["Approved"]]
	return frappe._dict(config=config, filters=filters, types=types)


def stage(row, config):
	return _(row.get(config.field) if config and row.get(config.field) else row.status)


def application_fields(config):
	return ["name", "employee", "from_date", "to_date", "status", *([config.field] if config else [])]


def authorized_report():
	if "hrms" not in frappe.get_installed_apps() or not frappe.db.exists("Report", REPORT):
		return
	report = frappe.get_cached_doc("Report", REPORT)
	if (
		report.ref_doctype == "Employee" and report.module == "HR" and report.is_standard == "Yes"
		and report.report_type == "Script Report" and not report.disabled and report.is_permitted()
		and frappe.has_permission(report.ref_doctype, "report")
	):
		return get_report_doc(REPORT)


def report_access(target, check):
	if target.kind == "Report" and target.name == REPORT and check == "report_metadata":
		return bool(authorized_report())


def report_metadata():
	report = authorized_report()
	if not report:
		raise frappe.PermissionError
	if frappe.response.docs is None:
		frappe.response.docs = []
	frappe.response.docs.append({
		key: report.get(key) for key in (
			"doctype", "name", "is_standard", "ref_doctype", "report_name", "report_type",
			"filters", "reference_report", "prepared_report",
		)
	})


@frappe.whitelist()
def get_events(start, end, filters=None):
	"""HRMS adds department rows independently. Respect an explicit employee selection."""
	from hrms.hr.doctype.leave_application.leave_application import get_events as native_events

	criteria = frappe.parse_json(filters or "[]")
	events = native_events(start, end, frappe.as_json(criteria))
	if not any(row[1] == "employee" for row in criteria):
		return events
	ids = {event["name"] for event in events if event.get("doctype") == leave.DOCTYPE}
	if not ids:
		return events
	company = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "company")
	config = leave.policy(company)
	rows = frappe.get_list(
		leave.DOCTYPE, filters=[row[:4] for row in criteria] + [["name", "in", list(ids)]],
		fields=application_fields(config), limit_page_length=0,
	)
	visible = {row.name: row for row in rows}
	result = []
	for event in events:
		if event.get("doctype") != leave.DOCTYPE:
			result.append(event)
		elif row := visible.pop(event["name"], None):
			event["title"] += " · " + stage(row, config)
			result.append(event)
	return result
