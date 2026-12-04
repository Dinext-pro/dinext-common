"""Access-controlled summaries of published Information Security events."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder.functions import Count
from frappe.utils import get_system_timezone

from dinext_common.infosec import journal
from dinext_common.infosec.events import APPLICATION, SOURCE_ID
from dinext_common.infosec.management import authorize
from dinext_common.infosec.recorder import make_event, record_observation

REPORT = "Information Security Metrics"
_METRIC_EVENTS = ("session.login", "privacy.access", "privacy.export")
_FILTERS = frozenset({"from_date", "to_date", "resource"})
_METRICS = (
	("login_attempts", "Completed Sign-in Attempts"),
	("login_failures", "Unsuccessful Sign-ins"),
	("login_denials", "Denied Sign-ins"),
	("login_errors", "Sign-in Processing Failures"),
	("personal_data_accesses", "Personal Data Disclosures"),
	("pending_events", "Events Awaiting Publication"),
	("quarantined_events", "Quarantined Events"),
)


def period(from_date, to_date):
	try:
		start = date.fromisoformat(from_date)
		end = date.fromisoformat(to_date)
		if from_date != start.isoformat() or to_date != end.isoformat() or not 0 <= (end - start).days < 366:
			raise ValueError
		zone = ZoneInfo(get_system_timezone())
		return (
			datetime.combine(start, time.min, zone).astimezone(timezone.utc),
			datetime.combine(end + timedelta(days=1), time.min, zone).astimezone(timezone.utc),
		)
	except (ValueError, TypeError, OverflowError, ZoneInfoNotFoundError):
		frappe.throw(_("Select a valid date range of up to 366 days."))


def _selection(filters):
	if isinstance(filters, str):
		try:
			filters = frappe.parse_json(filters)
		except ValueError:
			frappe.throw(_("Invalid security metrics filters."))
	if not isinstance(filters, dict) or not filters.keys() <= _FILTERS:
		frappe.throw(_("Invalid security metrics filters."))
	resource = filters.get("resource") or None
	if resource is not None and (not isinstance(resource, str) or not SOURCE_ID.fullmatch(resource)):
		frappe.throw(_("Invalid privacy resource."))
	lower, upper = period(filters.get("from_date"), filters.get("to_date"))
	return lower, upper, resource


def _during(field, lower, upper):
	return (field >= journal._db_time(lower)) & (field < journal._db_time(upper))


def authentication_totals(outcomes):
	denials = outcomes.get("denied", 0)
	errors = outcomes.get("failure", 0)
	return {
		"login_attempts": outcomes.get("success", 0) + denials + errors,
		"login_failures": denials + errors, "login_denials": denials, "login_errors": errors,
	}


def _publication_status(lower, upper):
	intake = DocType(journal.INTAKE)
	pending_metric = (
		(intake.status == "Pending") & intake.kind.isin(_METRIC_EVENTS) & _during(intake.occurred_at, lower, upper)
	)
	quarantined = (intake.status == "Quarantined") & (
		_during(intake.occurred_at, lower, upper)
		| (intake.occurred_at.isnull() & _during(intake.accepted_at, lower, upper))
	)
	statuses = dict(frappe.qb.from_(intake).select(intake.status, Count(intake.name))
		.where(intake.stream == APPLICATION).where(pending_metric | quarantined)
		.groupby(intake.status).run())
	return {"pending_events": statuses.get("Pending", 0), "quarantined_events": statuses.get("Quarantined", 0)}


def summarize(filters):
	lower, upper, resource = _selection(filters)
	application = DocType(journal.JOURNALS[APPLICATION])
	relevant = frappe.qb.from_(application).where(_during(application.occurred_at, lower, upper))
	logins = dict(relevant.select(application.outcome, Count(application.name))
		.where(application.kind == "session.login").groupby(application.outcome).run())
	disclosures = relevant.select(Count(application.name)).where(
		application.kind.isin(("privacy.access", "privacy.export")) & (application.privacy_disclosure == 1)
	)
	if resource:
		# The date and event kind are indexed. The bounded field lists the
		# resources whose sources contributed rows to each delivered file.
		like = "%|" + resource.replace("_", r"\_") + "|%"
		disclosures = disclosures.where(
			(application.target_name == resource) | application.privacy_export_resources.like(like)
		)
	timezone_name = get_system_timezone()
	zone = ZoneInfo(timezone_name)
	return {
		"from_date": lower.astimezone(zone).date().isoformat(),
		"to_date": (upper.astimezone(zone).date() - timedelta(days=1)).isoformat(),
		"timezone": timezone_name,
		"resource": resource,
		**authentication_totals(logins),
		"personal_data_accesses": disclosures.run()[0][0],
		**_publication_status(lower, upper),
	}


def _authorized_summary(filters, *, format=None):
	frappe.local.audit_private_response = True
	if format:
		authorize("export", target_type="Report", target_name=REPORT, stream=APPLICATION)
		result = summarize(filters)
		record_observation(make_event(
			"journal.export", "success", target_type="Report", target_name=REPORT, target_kind="report",
			details={"operation": "export", "stream": APPLICATION, "count": len(_METRICS)},
			context={"export": {"report_type": "security_metrics", "format": format, "row_count": len(_METRICS)}},
			independent_identity=True,
		), force=True)
		return result
	authorize(APPLICATION, target_type="Report", target_name=REPORT)
	return summarize(filters)


@frappe.whitelist(methods=["POST"])
def export_security_metrics(filters: dict | str):
	return _authorized_summary(filters, format="JSON")


@frappe.whitelist(methods=["POST"])
def download_security_metrics(filters: dict | str):
	from frappe.utils.xlsxutils import build_xlsx_response

	result = _authorized_summary(filters, format="XLSX")
	metadata = [
		[_("From Date"), result["from_date"]], [_("To Date"), result["to_date"]],
		[_("Time Zone"), result["timezone"]], [_("Privacy Resource"), result["resource"] or ""],
	]
	metrics = [[_(label), result[key]] for key, label in _METRICS]
	build_xlsx_response([[_("Indicator"), _("Total")], *metadata, *metrics], REPORT)


def execute(filters=None):
	if not filters or not filters.get("from_date") or not filters.get("to_date"):
		return [], []
	result = _authorized_summary(filters)
	columns = [
		{"fieldname": "indicator", "label": _("Indicator"), "fieldtype": "Data", "width": 315},
		{"fieldname": "total", "label": _("Total"), "fieldtype": "Int", "width": 115},
	]
	data = [{"indicator": _(label), "total": result[key]} for key, label in _METRICS]
	message = _("Dates use the site time zone {0}. Totals cover published events.").format(result["timezone"])
	if result["quarantined_events"]:
		message += " " + _("Totals may be incomplete because some events are quarantined.")
	return columns, data, message
