"""The default My Company layout and its calendar widget."""

import json

import frappe
from frappe import _
from frappe.desk.doctype.event.event import get_events
from frappe.desk.utils import slug
from frappe.utils import add_days, cint, get_datetime, now_datetime

from dinext_common.portal import news
from dinext_common.portal.access import eligible_record, readable_fields, text
from dinext_common.portal.cabinets.registry import field, select, tile

WORKSPACE = "My Company"
MARKER = "dinext_my_company_workspace"
EVENT = "Event"
UPCOMING = "portal_upcoming_events"
OCCASIONS = "section-company-occasions"


def prepare_workspace():
	"""Reserve the default page only if a site has no owner for its route."""
	if frappe.db.get_default(MARKER):
		return

	routes = {slug(WORKSPACE), slug(_(WORKSPACE, lang="ru"))}
	for doctype in ("Workspace", "Page", "DocType"):
		fields = ["name", "title"] if doctype == "Workspace" else ["name"]
		for row in frappe.get_all(doctype, fields=fields):
			if any(slug(row[key]) in routes for key in fields if row.get(key)):
				frappe.logger("dinext_portal").warning("My Company route belongs to %s %s", doctype, row.name)
				return
	frappe.db.set_default(MARKER, 1)


def event_categories():
	category = frappe.get_meta(EVENT).get_field("event_category")
	options = category.options if category and category.fieldtype == "Select" else ""
	return [value.strip() for value in (options or "").splitlines() if value.strip()]


def provider():
	from dinext_common.portal.employee_events import ASSET

	choices = [("", "")] + [(value, value) for value in event_categories()]
	category = select("category", "Event Category", choices)
	category.update(reqd=1, description=_("Only public events in this category are shown."))
	return {
		"pages": {WORKSPACE: page()} if frappe.db.get_default(MARKER) else {},
		"types": {
			UPCOMING: {
				"label": _("Upcoming Events"),
				"category": _(WORKSPACE),
				"app": "dinext_common",
				"load": __name__ + ".upcoming_events",
				"asset": ASSET,
				"fields": [
					category,
					field("days", "Days to Show", "Int", default=30),
					field("items", "Number of Records", "Int", default=3),
				],
			},
		},
	}


def page():
	return {
		"workspace": {"module": "Dinext Portal", "icon": "organization", "roles": [{"role": "Desk User"}]},
		"widgets": [
			tile(
				"company-org-chart",
				"shortcut",
				0,
				0,
				3,
				2,
				title="Organization Chart",
				target_type="Page",
				target="dinext-org-chart",
				icon="organization",
			),
			tile(
				"company-news",
				"news_published",
				0,
				2,
				8,
				12,
				title="Corporate News",
				border="accent",
				accent="blue",
				options=json.dumps({"items": 5}),
			),
			tile(
				"company-all-news",
				"shortcut",
				0,
				14,
				4,
				2,
				title="All News",
				target_type="DocType",
				target=news.ARTICLE,
				view="List",
			),
			tile(OCCASIONS, "section", 8, 2, 4, None, title="Colleague Events", columns=1),
			tile(
				"company-birthdays",
				"portal_birthdays",
				None,
				None,
				1,
				7,
				title="Birthdays",
				limit=5,
				parent=OCCASIONS,
			),
			tile(
				"company-anniversaries",
				"portal_anniversaries",
				None,
				None,
				1,
				7,
				title="Work Anniversaries",
				limit=5,
				parent=OCCASIONS,
			),
		],
	}


def upcoming_events(workspace, options):
	category = options.get("category")
	days = cint(options.get("days", 30))
	limit = cint(options.get("items", 3))
	if category not in event_categories() or not 1 <= days <= 90 or not 1 <= limit <= 20:
		return None
	if not frappe.has_permission(EVENT, "read") or {"subject", "starts_on", "all_day"} - readable_fields(
		EVENT
	):
		return None

	now = now_datetime()
	filters = {"event_type": "Public", "event_category": category, "status": "Open"}
	# The calendar includes a recurrence's last day when it follows the request start.
	occurrences = get_events(add_days(now.date(), -1), add_days(now.date(), days - 1), filters=filters)
	items = []
	permitted = {}
	for occurrence in sorted(
		(row for row in occurrences if row.starts_on), key=lambda row: (row.starts_on, row.name)
	):
		start = get_datetime(occurrence.starts_on)
		if start < now and (not occurrence.all_day or start.date() < now.date()):
			continue
		if occurrence.name not in permitted:
			permitted[occurrence.name] = eligible_record(EVENT, occurrence.name, filters)
		doc = permitted[occurrence.name]
		if doc and (subject := text(doc.subject)):
			items.append(
				{"subject": subject, "start": start, "all_day": bool(occurrence.all_day), "event": doc.name}
			)
			if len(items) == limit:
				break
	return {"items": items, "filters": filters}
