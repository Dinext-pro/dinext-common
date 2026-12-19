"""Only permitted names and calendar components leave this module."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, getdate

from dinext_common.infosec import privacy_consent
from dinext_common.portal.organization_chart import Organization, organization_records, safe_photo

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
		"portal_new_colleagues": {
			"label": _("New Colleagues"), "load": __name__ + ".new_colleagues", "asset": ASSET,
			"category": _("My Company"), "app": "dinext_common",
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


def event_settings(kind):
	if frappe.session.user == "Guest" or not frappe.db.exists("DocType", "Employee"):
		return None
	settings = frappe.get_single(SETTINGS)
	roles = {row.role for row in settings.get(f"{kind}_roles") or []}
	if not settings.get(f"{kind}_enabled") or not roles.intersection(frappe.get_roles()):
		return None
	days = cint(settings.get(f"{kind}_days"))
	if 1 <= days <= 366:
		return settings, days


def events(kind, today):
	configured = event_settings(kind)
	if configured is None:
		return None
	settings, days = configured
	birthday = kind == "birthday"
	if birthday and (not settings.birthday_policy or not privacy_consent.resources_enabled()):
		return None
	end = today + timedelta(days=days)
	# The chart has already checked the configured directory, document and organization rights.
	people = {person.employee: person for person in organization_records() if person.name}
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
		{"name": person.name, "day": event.day, "month": event.month, **person_photo(person)}
		for event, person in sorted(matches, key=lambda item: (item[0], item[1].name))
	]}


def person_photo(person):
	photo = safe_photo(person.image)
	return {"photo": photo} if photo else {}


def birthdays(workspace, options):
	return events("birthday", getdate())


def anniversaries(workspace, options):
	return events("anniversary", getdate())


def new_colleagues(workspace, options):
	configured = event_settings("new_colleague")
	if configured is None:
		return None
	_, days = configured
	org = Organization()
	if not org.people:
		return {"items": []}

	today = getdate()
	# The configured audience may see when an authorized directory entry is recent.
	# The projection uses the directory key and omits the actual joining date.
	names = frappe.get_all(
		"Employee",
		filters={
			"name": ["in", list(org.by_employee)],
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
	return {"items": items}
