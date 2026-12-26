"""Only permitted names and calendar components leave this module."""

import json
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import getdate

from dinext_common.dinext_dashboard.permissions import require
from dinext_common.infosec import privacy_consent
from dinext_common.portal import chart_levels
from dinext_common.portal.organization_chart import Organization, organization_records, safe_photo

ASSET = "dinext-employee-events.bundle.js"
DEFAULT_DAYS = 30
KINDS = {
	"portal_birthdays": ("birthday", "birthdays"),
	"portal_anniversaries": ("anniversary", "anniversaries"),
	"portal_new_colleagues": ("new_colleague", "new_colleagues"),
}


def widget_types():
	from dinext_common.portal.employee_appointments import KIND, widget_type

	labels = {
		"portal_birthdays": _("Birthdays"),
		"portal_anniversaries": _("Work Anniversaries"),
		"portal_new_colleagues": _("New Colleagues"),
	}
	types = {
		kind: {
			"label": labels[kind],
			"load": f"{__name__}.{loader}",
			"asset": ASSET,
			"category": _("My Company"),
			"app": "dinext_common",
			"configure_role": "System Manager",
			"validate_settings": f"{__name__}.validate_settings",
			"fields": [
				{"fieldname": "days", "fieldtype": "Int", "label": _("Days to Show"), "default": DEFAULT_DAYS},
				*([chart_levels.field(person_link=True)] if kind == "portal_new_colleagues" else []),
				*([{
					"fieldname": "policy",
					"fieldtype": "Link",
					"options": privacy_consent.POLICY,
					"label": _("Birthday Consent Policy"),
					"filters": {"active_version": ["is", "set"]},
				}] if kind == "portal_birthdays" else []),
			],
		}
		for kind, (_prefix, loader) in KINDS.items()
	}
	types[KIND] = widget_type()
	return types


def valid_period(days):
	return type(days) is int and 1 <= days <= 366


def published_policy(policy):
	return bool(policy and frappe.db.get_value(privacy_consent.POLICY, policy, "active_version"))


def validate_settings(previous, config, change):
	birthday = config["kind"] == "portal_birthdays"
	old = json.loads(previous["options"])
	try:
		options = json.loads(change.get("options") or "{}")
	except (ValueError, TypeError):
		frappe.throw(_("Invalid options in employee event settings."))
	allowed = {"days"}
	if birthday:
		allowed.add("policy")
	elif config["kind"] == "portal_new_colleagues":
		allowed.add("node_types")
	require(isinstance(options, dict) and options.keys() <= allowed)
	options = {"days": DEFAULT_DAYS, **old, **options}
	if "node_types" in options:
		options["node_types"] = chart_levels.selected(options)
	if not valid_period(options["days"]):
		frappe.throw(_("Choose a period from 1 to 366 days."))
	if birthday:
		policy = options.get("policy")
		if policy is not None and not isinstance(policy, str):
			frappe.throw(_("Select a published birthday consent policy."))
		changed = policy != old.get("policy")
		if policy and changed and not frappe.has_permission(privacy_consent.POLICY, "select", doc=policy):
			frappe.throw(
				_("Selecting a new birthday policy requires access to published consent policies."),
				frappe.PermissionError,
			)
		if not config["disabled"] and not privacy_consent.resources_enabled():
			frappe.throw(_("Enable privacy controls before publishing birthdays."))
		if (not config["disabled"] or (changed and policy)) and not published_policy(policy):
			frappe.throw(_("Select a published birthday consent policy."))
	return json.dumps(options, ensure_ascii=False)


def next_occurrence(start, today):
	"""Follow the calendar even when a leap-day employee has no exact anniversary."""
	for year in (today.year, today.year + 1):
		try:
			event = start.replace(year=year)
		except ValueError:
			event = start.replace(year=year, day=28)
		if event >= today and year > start.year:
			return event


def consented(user, policy):
	if not user or user in ("Guest", "Administrator", "System") or not policy:
		return False
	if not frappe.get_cached_value("User", user, "enabled"):
		return False
	# Reject ambiguous links, including a second active employee outside the directory.
	if frappe.db.count("Employee", {"user_id": user, "status": "Active"}) != 1:
		return False
	try:
		return any(
			term.policy == policy and term.action == "accept"
			for term in privacy_consent.personal_terms(user)
		)
	except (frappe.PermissionError, frappe.DoesNotExistError):
		return False


def period(options):
	if frappe.session.user == "Guest" or not frappe.db.exists("DocType", "Employee"):
		return None
	days = options.get("days")
	return days if valid_period(days) else None


def team_scope(workspace):
	from dinext_common.portal.cabinets.registry import TEAM

	if workspace == TEAM:
		from dinext_common.portal.cabinets.widgets import actor, team

		return set(team(actor()))
	return None


def events(kind, today, options, *, scope=None):
	days = period(options)
	if days is None:
		return None
	birthday = kind == "birthday"
	policy = options.get("policy")
	if birthday and (not privacy_consent.resources_enabled() or not published_policy(policy)):
		return None
	end = today + timedelta(days=days)
	# The chart has already checked the configured directory, document and organization rights.
	people = {
		person.employee: person
		for person in organization_records()
		if person.name and (scope is None or person.employee in scope)
	}
	matches = []
	date_field = "date_of_birth" if birthday else "date_of_joining"
	if people:
		rows = frappe.get_all(
			"Employee",
			filters={"status": "Active", "name": ["in", list(people)]},
			fields=["name", date_field] + (["user_id"] if birthday else []),
		)
		for row in rows:
			if not row.get(date_field):
				continue
			event = next_occurrence(getdate(row[date_field]), today)
			if event and event < end and (not birthday or consented(row.user_id, policy)):
				matches.append((event, people[row.name]))
	return {
		"items": [
			{"name": person.name, "day": event.day, "month": event.month, **person_photo(person)}
			for event, person in sorted(matches, key=lambda item: (item[0], item[1].name))
		]
	}


def person_photo(person):
	photo = safe_photo(person.image)
	return {"photo": photo} if photo else {}


def birthdays(workspace, options):
	return events("birthday", getdate(), options, scope=team_scope(workspace))


def anniversaries(workspace, options):
	return events("anniversary", getdate(), options, scope=team_scope(workspace))


def new_colleagues(workspace, options):
	days = period(options)
	if days is None:
		return None
	org = Organization()
	scope = team_scope(workspace)
	if not org.people or scope == set():
		return {"items": []}

	today = getdate()
	# The configured audience may see when an authorized directory entry is recent.
	# The projection uses the directory key and omits the actual joining date.
	names = frappe.get_all(
		"Employee",
		filters={
			"name": ["in", list(org.by_employee if scope is None else scope.intersection(org.by_employee))],
			"status": "Active",
			"date_of_joining": ["between", [today - timedelta(days=days - 1), today]],
		},
		pluck="name",
		order_by="date_of_joining desc, name asc",
		limit=5,
	)
	items = []
	for name in names:
		person = org.by_employee[name]
		department = next(
			(label for kind, key, label in org.structural_path(person) if kind == "department" and key == person.department),
			None,
		)
		items.append({
			"name": person.name, "title": person.title, "department": department, "key": person.key,
			**person_photo(person),
		})
	return chart_levels.person_items(items, options)
