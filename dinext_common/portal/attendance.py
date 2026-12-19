"""Opt-in attendance of public Desk workspaces. Never accept a user, date or route."""

import hashlib
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.desk.query_report import get_report_doc
from frappe.query_builder.functions import Count
from frappe.utils import get_system_timezone, getdate

from dinext_common.dinext_dashboard.permissions import allowed_page, visible_pages
from dinext_common.dinext_dashboard.providers.access import _valid_report_references
from dinext_common.infosec.identity import document_reference
from dinext_common.portal.cabinets.registry import CABINET, TEAM
from dinext_common.portal.company_workspace import WORKSPACE as COMPANY

SETTINGS = "Desk Attendance Settings"
VISIT = "Desk Workspace Visit"
REPORTS = ("Desk Attendance", "Workspace Popularity")
DEFAULT_WORKSPACES = (COMPANY, TEAM, CABINET)
WORKSPACES_INITIALIZED = "dinext_attendance_workspaces_initialized"


def ensure_default_workspaces():
	"""Complete the standard selection as dashboards become available."""
	state = frappe.db.get_default(WORKSPACES_INITIALIZED)
	print("[DEBUG-attendance] initialize", frappe.flags.in_install, frappe.flags.in_migrate, state, flush=True)
	if str(state) == "1":
		return

	config = frappe.get_single(SETTINGS)
	selected = [row.workspace for row in config.workspaces]
	if selected and state != "pending":
		frappe.db.set_default(WORKSPACES_INITIALIZED, 1)
		return

	available = set(frappe.get_all(
		"Workspace", filters={"name": ("in", DEFAULT_WORKSPACES), "public": 1, "is_hidden": 0},
		pluck="name",
	))
	print("[DEBUG-attendance] lookup", sorted(available), selected, flush=True)
	if not available:
		return
	defaults = [workspace for workspace in DEFAULT_WORKSPACES if workspace in available]
	if selected != defaults:
		config.set("workspaces", [{"workspace": workspace} for workspace in defaults])
		config.flags.seeding_tracked_workspaces = True
		config.save(ignore_permissions=True)

	state = 1 if tuple(defaults) == DEFAULT_WORKSPACES else "pending"
	frappe.db.set_default(WORKSPACES_INITIALIZED, state)


def is_attendance_report(name):
	return bool(frappe.db.exists("Report", {"name": name, "ref_doctype": VISIT}))


def authorized_report(name):
	report = frappe.get_cached_doc("Report", name)
	if (
		report.ref_doctype != VISIT or report.disabled or not report.is_permitted()
		or not _valid_report_references(report)
	):
		return None

	source = get_report_doc(name)
	if source.ref_doctype == VISIT and source.is_standard == "Yes" and source.report_type == "Script Report":
		return report


def report_access(target, check):
	if target.kind == "Report" and is_attendance_report(target.name):
		if "System Manager" not in frappe.get_roles():
			return False
		if check == "report_metadata":
			return bool(authorized_report(target.name))


def report_metadata(name):
	# Use the report's normal permission checks before handing Desk its display metadata.
	require_manager()
	report = authorized_report(name)
	if report is None:
		raise frappe.PermissionError
	if frappe.response.docs is None:
		frappe.response.docs = []
	frappe.response.docs.append({
		key: report.get(key) for key in (
			"doctype", "name", "is_standard", "ref_doctype", "report_name", "report_type",
			"filters", "reference_report", "prepared_report",
		)
	})

def settings():
	return frappe.get_cached_doc(SETTINGS)


def selected(config):
	return {row.workspace for row in config.workspaces if row.workspace} if config.enabled else set()


def add_to_boot(bootinfo):
	if not frappe.db.exists("DocType", SETTINGS):
		return
	config = settings()
	if "System Manager" in frappe.get_roles():
		bootinfo.dinext_attendance_zone = config.time_zone or get_system_timezone()
	names = selected(config)
	if names and frappe.session.user != "Guest":
		bootinfo.dinext_attendance = sorted(names.intersection(visible_pages()))


def today(config):
	return datetime.now(ZoneInfo(config.time_zone or get_system_timezone())).date()


@frappe.whitelist(methods=["POST"])
def record_visit(workspace: str, visit_id: str):
	config = settings()
	if workspace not in selected(config):
		return
	page = allowed_page(workspace, visible_pages())
	if not page.public or page.is_hidden:
		raise frappe.PermissionError(_("Not permitted"))
	try:
		token = UUID(visit_id)
		if token.version != 4:
			raise ValueError
	except (TypeError, AttributeError, ValueError):
		frappe.throw(_("Invalid visit identifier."))
	visitor = document_reference("User", frappe.session.user)
	if not visitor:
		return
	# Only this narrow server operation can append events. The database primary
	# key handles concurrent replays, including deliveries after midnight.
	key = hashlib.sha256(f"{visitor}/{token.hex}".encode()).hexdigest()
	frappe.get_doc(
		doctype=VISIT, name=key, workspace=page.name, visit_date=today(config), visitor=visitor,
	).db_insert(ignore_if_duplicate=True)


def require_manager():
	if "System Manager" not in frappe.get_roles():
		raise frappe.PermissionError(_("Not permitted"))


def counts(start, end, *, group=None):
	require_manager()
	visit = frappe.qb.DocType(VISIT)
	query = (
		frappe.qb.from_(visit)
		.select(Count(visit.name).as_("visits"), Count(visit.visitor).distinct().as_("visitors"))
		.where(visit.visit_date.between(start, end))
	)
	if group:
		column = {"day": visit.visit_date, "workspace": visit.workspace}[group]
		query = query.select(column.as_("bucket")).groupby(column)
	return query.run(as_dict=True)


def period(filters):
	config = settings()
	end = getdate(filters.get("to_date") or today(config))
	start = getdate(filters.get("from_date") or end - timedelta(days=6))
	if not start or not end or end < start:
		frappe.throw(_("The end date must be on or after the start date."))
	return start, end


def summary_config():
	if not selected(settings()):
		return _("Collection is off. Only previously recorded visits are shown.")


def attendance(filters=None):
	require_manager()
	start, end = period(filters or {})
	days = (end - start).days + 1
	if days > 366:
		frappe.throw(_("Select up to 366 days for the attendance report."))
	by_day = {getdate(row.bucket): row for row in counts(start, end, group="day")}
	data = []
	for offset in range(days):
		day = start + timedelta(days=offset)
		row = by_day.get(day, {})
		data.append({"day": day, "visits": row.get("visits", 0), "visitors": row.get("visitors", 0)})
	columns = [
		{"label": _("Date"), "fieldname": "day", "fieldtype": "Date", "width": 140},
		{"label": _("Visits"), "fieldname": "visits", "fieldtype": "Int", "width": 120},
		{"label": _("Daily Active Users"), "fieldname": "visitors", "fieldtype": "Int", "width": 195},
	]
	week = counts(end - timedelta(days=6), end)[0]
	summary = [{
		"value": week.visitors, "datatype": "Int",
		"label": _("Unique visitors in the seven days ending {0}").format(frappe.utils.formatdate(end)),
	}]
	chart = {
		"type": "line",
		"data": {
			"labels": [frappe.utils.formatdate(d["day"]) for d in data],
			"datasets": [{"name": _("Daily Active Users"), "values": [d["visitors"] for d in data]}],
		},
	}
	return columns, data, summary_config(), chart, summary


def popularity(filters=None):
	require_manager()
	start, end = period(filters or {})
	rows = sorted(counts(start, end, group="workspace"), key=lambda row: (-row.visits, row.bucket))
	data = [{"workspace": _(row.bucket), "visits": row.visits, "visitors": row.visitors} for row in rows]
	columns = [
		{"label": _("Workspace"), "fieldname": "workspace", "fieldtype": "Data", "width": 260},
		{"label": _("Visits"), "fieldname": "visits", "fieldtype": "Int", "width": 120},
		{"label": _("Unique Visitors"), "fieldname": "visitors", "fieldtype": "Int", "width": 180},
	]
	chart = {
		"type": "bar",
		"data": {
			"labels": [d["workspace"] for d in data],
			"datasets": [
				{"name": _("Visits"), "values": [d["visits"] for d in data]},
				{"name": _("Unique Visitors"), "values": [d["visitors"] for d in data]},
			],
		},
	}
	return columns, data, summary_config(), chart


@frappe.whitelist()
def status_card(filters=None):
	require_manager()
	return _("Collection is on") if selected(settings()) else _("Collection is off")


def visitors_card(days):
	require_manager()
	end = today(settings())
	data = counts(end - timedelta(days=days - 1), end)[0]
	return {"value": data.visitors, "fieldtype": "Int", "route": ["query-report", "Desk Attendance"]}


@frappe.whitelist()
def today_card(filters=None):
	return visitors_card(1)


@frappe.whitelist()
def week_card(filters=None):
	return visitors_card(7)
