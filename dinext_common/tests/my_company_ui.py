"""Disposable fixtures for My Company on the local or CI site."""

from datetime import timedelta

import frappe
from frappe.utils import add_years, getdate, now_datetime
from frappe.utils.global_search import delete_for_document

from dinext_common.dinext_dashboard import layouts
from dinext_common.portal import announcements, company_workspace, employee_events, news
from dinext_common.tests import organization_chart_ui
from dinext_common.tests.corporate_news_ui import SETTING_FIELDS, _sync_search

CACHE = "my-company-ui:"
EVENT_FIELDS = (
	"birthday_enabled",
	"anniversary_enabled",
	"anniversary_roles",
	"anniversary_days",
	"new_colleague_enabled",
	"new_colleague_roles",
	"new_colleague_days",
)


def seed():
	organization_chart_ui.check_site()
	data = organization_chart_ui.seed()
	run = data["run"]
	created = []
	settings = frappe.get_single(employee_events.SETTINGS)
	before = settings.as_dict()
	alert = frappe.get_single(announcements.SETTINGS)
	current_layout = layouts.get_layout(company_workspace.WORKSPACE, layouts.PUBLIC)
	frappe.cache.set_value(
		CACHE + run,
		{
			"events": {key: before[key] for key in EVENT_FIELDS},
			"alerts": {key: alert.get(key) for key in SETTING_FIELDS},
			"layout": current_layout.definition if current_layout else None,
		},
		expires_in_sec=7200,
	)

	def add(doctype, name, **fields):
		doc = frappe.get_doc({"doctype": doctype, "name": name, **fields})
		doc.db_insert()
		created.append((doctype, name))
		return name

	try:
		for user in (data["viewer"], data["restricted"]):
			frappe.get_doc("User", user).add_roles(news.READER)
		frappe.get_doc("User", data["viewer"]).add_roles("Workspace Manager", news.AUTHOR)
		role = f"My Company Viewers {run}"
		frappe.get_doc({"doctype": "Role", "role_name": role}).insert()
		created.append(("Role", role))
		for user in (data["viewer"], data["restricted"]):
			frappe.get_doc("User", user).add_roles(role)

		today = getdate()
		for key, date in {
			"lead": add_years(today, -1),
			"alina": today - timedelta(days=2),
			"vera": today - timedelta(days=31),
			"hidden": today - timedelta(days=1),
		}.items():
			frappe.db.set_value("Employee", data[key], "date_of_joining", date)
		settings.update(
			{
				"birthday_enabled": 0,
				"anniversary_enabled": 1,
				"anniversary_roles": [{"role": role}],
				"anniversary_days": 30,
				"new_colleague_enabled": 1,
				"new_colleague_roles": [{"role": role}],
				"new_colleague_days": 30,
			}
		).save()
		if current_layout:
			layouts.write(company_workspace.WORKSPACE, layouts.PUBLIC, {})

		topic = add(news.CATEGORY, f"Company News {run}", category_title=f"Company News {run}")
		data["topic"] = topic
		stamp = now_datetime()
		data["search"] = f"WorkplaceScope{run}"
		for key, employer in (("shared", ""), ("addressed", data["company"]), ("foreign", data["other"])):
			title = f"{data['search']} {key}"
			add(
				news.ARTICLE,
				title,
				headline=title,
				topic=topic,
				company=employer,
				docstatus=1,
				workflow_state="News Approved",
				article="<p>Company news for local acceptance.</p>",
				published_on=stamp - timedelta(seconds=10),
				pinned=1,
				rating_visibility="Private",
				priority="Urgent" if key == "shared" else "Normal",
				owner=data["viewer"],
			)
			_sync_search(title)
			data[key + "_article"] = title
		alert.update({key: None for key in SETTING_FIELDS})
		alert.update(
			{
				"enabled": 1,
				"document_type": news.ARTICLE,
				"headline_field": "headline",
				"urgency_field": "priority",
				"urgency_value": "Urgent",
				"company_field": "company",
				"starts_field": "published_on",
				"required_role": role,
			}
		).save()

		data["event_category"] = "Sent/Received Email"
		for event_type in ("Public", "Private"):
			name = f"Company Calendar {run} {event_type}"
			add(
				"Event",
				name,
				subject=name,
				event_type=event_type,
				event_category=data["event_category"],
				starts_on=stamp + timedelta(minutes=30),
				status="Open",
				send_reminder=0,
			)
			data[event_type.lower() + "_event"] = name
		data["draft"] = f"Company Draft {run}"
		frappe.cache.set_value(CACHE + run + ":records", created, expires_in_sec=7200)
		frappe.db.commit()
		return data
	except Exception:
		frappe.db.rollback()
		organization_chart_ui.cleanup(run)
		raise


def hide_anniversaries(run):
	organization_chart_ui.check_site()
	if not frappe.cache.get_value(CACHE + run):
		raise frappe.PermissionError
	frappe.db.set_single_value(employee_events.SETTINGS, "anniversary_enabled", 0)
	frappe.db.commit()
	return True


def cleanup(run, draft=None):
	organization_chart_ui.check_site()
	backup = frappe.cache.get_value(CACHE + run)
	if not backup:
		return True
	frappe.get_single(employee_events.SETTINGS).update(backup["events"]).save()
	frappe.get_single(announcements.SETTINGS).update(backup["alerts"]).save()
	current_layout = layouts.get_layout(company_workspace.WORKSPACE, layouts.PUBLIC)
	if current_layout:
		if backup["layout"] is not None:
			current_layout.db_set("definition", backup["layout"])
		else:
			frappe.delete_doc(layouts.LAYOUT, current_layout.name, ignore_permissions=True)
	if draft and frappe.db.exists(
		news.ARTICLE, {"name": draft, "headline": f"Company Draft {run}", "docstatus": 0}
	):
		frappe.delete_doc(news.ARTICLE, draft, ignore_permissions=True)
	created = frappe.cache.get_value(CACHE + run + ":records") or []
	for doctype, name in reversed(created):
		if doctype == "Role":
			continue
		if doctype == news.ARTICLE and frappe.db.exists(doctype, name):
			delete_for_document(frappe.get_doc(doctype, name))
		frappe.db.delete(doctype, {"name": name})
		frappe.clear_document_cache(doctype, name)
	organization_chart_ui.cleanup(run)
	for doctype, name in created:
		if doctype == "Role":
			frappe.delete_doc_if_exists(doctype, name, force=True)
	frappe.db.commit()
	frappe.cache.delete_value(CACHE + run)
	frappe.cache.delete_value(CACHE + run + ":records")
	return True
