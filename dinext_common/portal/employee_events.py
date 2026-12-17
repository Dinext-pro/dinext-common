"""Only permitted names and calendar components leave this module."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, getdate

from dinext_common.infosec import privacy_consent
from dinext_common.portal.organization_chart import organization_records

SETTINGS = "Portal Employee Event Settings"
ASSET = "dinext-employee-events.bundle.js"


def widget_types():
	return {
		"portal_birthdays": {
			"label": _("Birthdays"), "load": __name__ + ".birthdays", "asset": ASSET,
		},
		"portal_anniversaries": {
			"label": _("Work Anniversaries"), "load": __name__ + ".anniversaries", "asset": ASSET,
		},
	}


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


def events(kind, today):
	if frappe.session.user == "Guest" or not frappe.db.exists("DocType", "Employee"):
		return None
	settings = frappe.get_single(SETTINGS)
	roles = {row.role for row in settings.get(f"{kind}_roles") or []}
	if not settings.get(f"{kind}_enabled") or not roles.intersection(frappe.get_roles()):
		return None
	birthday = kind == "birthday"
	if birthday and (not settings.birthday_policy or not privacy_consent.resources_enabled()):
		return None
	days = cint(settings.get(f"{kind}_days"))
	if not 1 <= days <= 366:
		return None
	end = today + timedelta(days=days)
	# The chart has already checked the configured directory, document and organization rights.
	people = {person.employee: person.name for person in organization_records() if person.name}
	matches = []
	date_field = "date_of_birth" if birthday else "date_of_joining"
	if people:
		rows = frappe.get_all(
			"Employee", filters={"status": "Active", "name": ["in", list(people)]},
			fields=["name", date_field] + (["user_id"] if birthday else []),
		)
		for row in rows:
			if not row.get(date_field):
				continue
			event = next_occurrence(getdate(row[date_field]), today)
			if event and event < end and (not birthday or consented(row.user_id, settings.birthday_policy)):
				matches.append((event, people[row.name]))
	return {"items": [
		{"name": name, "day": event.day, "month": event.month}
		for event, name in sorted(matches)
	]}


def birthdays(workspace, options):
	return events("birthday", getdate())


def anniversaries(workspace, options):
	return events("anniversary", getdate())
