"""Disposable fixtures for My Company on the local or CI site."""

import json
import os
import re
from datetime import timedelta
from pathlib import Path

import frappe
from frappe.model import table_fields
from frappe.utils import add_years, getdate, now_datetime
from frappe.utils.global_search import delete_for_document

from dinext_common.dinext_dashboard import api, layouts, shared_settings
from dinext_common.portal import announcements, company_workspace, editorial, news
from dinext_common.tests import organization_chart_ui
from dinext_common.tests.corporate_news_ui import SETTING_FIELDS, _allow_articles_in_search, _sync_search, _user_session
from dinext_common.tests.portal_portrait_ui import attach_portrait


def snapshot_path(run):
	if not isinstance(run, str) or not re.fullmatch(r"[a-z0-9]{9}", run):
		raise frappe.PermissionError
	return Path(frappe.get_site_path("private", f"dinext-my-company-ui-{run}.json"))


def settings_snapshot(doc, fields):
	stored = frappe.db.get_singles_dict(doc.doctype)
	rows = doc.as_dict()
	return {
		key: rows[key] if doc.meta.get_field(key).fieldtype in table_fields else stored.get(key)
		for key in fields
	}


def restore_settings(doc, values):
	# A fixture can start with an unsaved singleton or with settings from before a migration.
	for key, value in values.items():
		if doc.meta.get_field(key).fieldtype in table_fields:
			doc.set(key, value or [])
			for row in doc.get(key):
				row.set("__islocal", 1)
			doc.update_child_table(key)
		elif value is None:
			frappe.db.delete("Singles", {"doctype": doc.doctype, "field": key})
		else:
			frappe.db.set_single_value(doc.doctype, key, value, update_modified=False)
	frappe.clear_document_cache(doc.doctype, doc.name)


def grant_ci_calendar_access(add, role, run):
	event = company_workspace.EVENT
	# Extend the active permission layer so other CI roles retain their existing access.
	permission_table = (
		"Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": event}) else "DocPerm"
	)
	add(
		permission_table,
		frappe.generate_hash(),
		parent=event,
		parenttype="DocType",
		parentfield="permissions",
		role=role,
		permlevel=0,
		read=1,
		# Event is read_only in Frappe metadata. The native Desk route requires a create or write grant.
		create=1,
	)
	if frappe.db.exists("DocType", "DocType Permission"):
		pattern = frappe.db.escape(f"Company Calendar {run} %")
		condition = f"`tabEvent`.`name` like {pattern}"
		for rule in frappe.get_all("DocType Permission", filters={"ref_doctype": event}, pluck="name"):
			add(
				"DocType Permission Condition",
				frappe.generate_hash(),
				parent=rule,
				parenttype="DocType Permission",
				parentfield="conditions",
				role=role,
				perm_level="Full Access",
				script=f"conditions = {condition!r}",
			)
	frappe.clear_cache(doctype=event)
	frappe.cache.delete_value("doctype_permission_map")


def add_feed_pages(add, data, topic, stamp, created):
	"""Use the normal private cover route and enough permitted rows to cross a page boundary."""
	data["page_size"] = editorial.NEWS_PAGE_SIZE
	for index in range(editorial.NEWS_PAGE_SIZE):
		title = f"Company bulletin {data['run']} {index}"
		add(
			news.ARTICLE,
			title,
			headline=title,
			subtitle=f"Bulletin details {index}",
			topic=topic,
			publication_kind=data["bulletin_kind"],
			company=data["company"],
			article="<p>Company update.</p>",
			published_on=stamp - timedelta(minutes=index + 1),
			pinned=1,
			rating_visibility="Private",
			priority="Normal",
			owner=data["viewer"],
		)
		if index == 0:
			data["covered_article"] = title
			icon = Path(
				frappe.get_app_path("dinext_common", "public", "images", "workflow-icons", "calendar.png")
			)
			cover = frappe.get_doc(
				doctype="File",
				file_name=f"calendar-{data['run']}.png",
				attached_to_doctype=news.ARTICLE,
				attached_to_name=title,
				attached_to_field="cover_image",
				content=icon.read_bytes(),
				is_private=1,
			).insert(ignore_permissions=True)
			created.append(("File", cover.name))
			frappe.db.set_value(news.ARTICLE, title, "cover_image", cover.file_url)
		frappe.db.set_value(news.ARTICLE, title, {"docstatus": 1, "workflow_state": "News Approved"})
		data["last_article"] = title


def add_appointments(add, data, today, created):
	run = data["run"]
	if not frappe.db.exists("DocType", "Employee Promotion"):
		return
	designation = f"Company appointment {run}"
	add("Designation", designation, designation_name=designation)
	data["appointment_title"] = designation
	for key, employee, effective, docstatus in (
		("current", data["alina"], today, 1),
		("draft", data["vera"], today, 0),
		("future", data["vera"], today + timedelta(days=1), 1),
	):
		name = add(
			"Employee Promotion", f"Company appointment {run} {key}",
			employee=employee, promotion_date=effective, company=data["company"], docstatus=docstatus,
		)
		add(
			"Employee Property History", f"{name} property", parent=name, parenttype="Employee Promotion",
			parentfield="promotion_details", idx=1, fieldname="designation", property="Designation",
			current=data["analyst"], new=designation,
		)
	permission = frappe.get_doc(
		doctype="User Permission", user=data["restricted"], allow="Employee",
		for_value=data["vera"], apply_to_all_doctypes=0, applicable_for="Employee Promotion",
	).insert(ignore_permissions=True)
	created.append(("User Permission", permission.name))


def seed():
	organization_chart_ui.check_site()
	data = organization_chart_ui.seed()
	run = data["run"]
	created = []
	alert = frappe.get_single(announcements.SETTINGS)
	current_layout = layouts.get_layout(company_workspace.WORKSPACE, layouts.PUBLIC)
	stage = snapshot_path(run)
	backup = {
		"alerts": settings_snapshot(alert, SETTING_FIELDS),
		"layout": current_layout.definition if current_layout else None,
		"layout_enabled": current_layout.enabled if current_layout else None,
		"records": created,
	}

	def add(doctype, name, **fields):
		doc = frappe.get_doc({"doctype": doctype, "name": name, **fields})
		doc.db_insert()
		created.append((doctype, name))
		return name

	try:
		for person in (data["lead"], data["alina"]):
			created.append(("File", attach_portrait(person, run)))
		role = f"My Company Viewers {run}"
		frappe.get_doc({"doctype": "Role", "role_name": role}).insert()
		created.append(("Role", role))
		if frappe.local.site == "ci.test":
			grant_ci_calendar_access(add, role, run)
		calendar_role = os.environ.get("DINEXT_MY_COMPANY_TEST_EVENT_ROLE")
		for user in (data["viewer"], data["restricted"]):
			reader = frappe.get_doc("User", user)
			roles = [news.READER, role]
			if calendar_role:
				roles.append(calendar_role)
			reader.add_roles(*roles)
			if not frappe.has_permission(company_workspace.EVENT, "read", user=user):
				raise RuntimeError(
					"Set DINEXT_MY_COMPANY_TEST_EVENT_ROLE to an existing test role that can read Event"
				)
		frappe.get_doc("User", data["viewer"]).add_roles("Workspace Manager", news.AUTHOR)
		editor_roles = ["Workspace Manager", "System Manager", role]
		if calendar_role:
			editor_roles.append(calendar_role)
		editor = frappe.get_doc(
			doctype="User",
			email=f"event-editor-{run}@example.invalid",
			first_name="Event Editor",
			user_type="System User",
			language="en",
			send_welcome_email=0,
			new_password=data["password"],
			roles=[{"role": name} for name in editor_roles],
		).insert(ignore_permissions=True)
		created.append(("User", editor.name))
		data["event_editor"] = editor.name
		data["event_role"] = role

		today = getdate()
		for key, date in {
			"lead": add_years(today, -1),
			"alina": today - timedelta(days=2),
			"vera": today - timedelta(days=31),
			"hidden": today - timedelta(days=1),
		}.items():
			frappe.db.set_value("Employee", data[key], "date_of_joining", date)
		fixture_layout = layouts.write(
			company_workspace.WORKSPACE,
			layouts.PUBLIC,
			{
				"company-anniversaries": {
					shared_settings.KEY: {
						"kind": "portal_anniversaries",
						"options": '{"days": 30}',
						"roles": [role],
						"disabled": False,
					}
				}
			},
		)
		backup["fixture_layout"] = fixture_layout.definition

		topic = add(news.CATEGORY, f"Company News {run}", category_title=f"Company News {run}")
		data["topic"] = topic
		data["second_topic"] = add(news.CATEGORY, f"Company Briefings {run}", category_title=f"Company Briefings {run}")
		data["bulletin_kind"] = add("Publication Kind", f"Company Bulletin {run}", kind_name=f"Company Bulletin {run}")
		guide = add("Publication Kind", f"Company Guide {run}", kind_name=f"Company Guide {run}")
		if search_row := _allow_articles_in_search():
			created.append(("Global Search DocType", search_row))
		stamp = now_datetime()
		data["search"] = f"WorkplaceScope{run}"
		for key, employer in (("shared", ""), ("addressed", data["company"]), ("foreign", data["other"])):
			title = f"{data['search']} {key}"
			add(
				news.ARTICLE,
				title,
				headline=title,
				topic=data["second_topic"] if key == "shared" else topic,
				publication_kind=data["bulletin_kind"] if key == "shared" else guide,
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
		add_feed_pages(add, data, topic, stamp, created)
		add_appointments(add, data, today, created)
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
		# Keep the fixture's snapshot through Desk cache clears during the run.
		stage.touch(mode=0o600, exist_ok=False)
		stage.write_text(frappe.as_json(backup), encoding="utf-8")
		frappe.db.commit()
		return data
	except Exception:
		frappe.db.rollback()
		organization_chart_ui.cleanup(run)
		stage.unlink(missing_ok=True)
		raise


def reset_personal_layout(run):
	organization_chart_ui.check_site()
	if not snapshot_path(run).is_file():
		raise frappe.PermissionError
	with _user_session(f"organization-chart-{run}-restricted@example.invalid"):
		workspace = company_workspace.WORKSPACE
		revision = api.get_dashboard(workspace)["revision"]
		api.save_layout(workspace, revision, {}, reset=1)
	frappe.db.commit()
	return True


def reset_shared_layout(run):
	organization_chart_ui.check_site()
	stage = snapshot_path(run)
	if not stage.is_file():
		raise frappe.PermissionError
	snapshot = json.loads(stage.read_text(encoding="utf-8"))
	layout = layouts.get_layout(company_workspace.WORKSPACE, layouts.PUBLIC)
	layout.db_set({"definition": snapshot["fixture_layout"], "enabled": 1})
	frappe.db.commit()
	return True


def hide_anniversaries(run):
	organization_chart_ui.check_site()
	if not snapshot_path(run).is_file():
		raise frappe.PermissionError
	doc = layouts.get_layout(company_workspace.WORKSPACE, layouts.PUBLIC)
	rows = layouts.changes(doc)
	rows["company-anniversaries"][shared_settings.KEY]["disabled"] = True
	layouts.write(company_workspace.WORKSPACE, layouts.PUBLIC, rows)
	frappe.db.commit()
	return True


def cleanup(run):
	organization_chart_ui.check_site()
	stage = snapshot_path(run)
	user = f"organization-chart-{run}-viewer@example.invalid"
	if not stage.is_file():
		if frappe.db.exists("User", user):
			raise RuntimeError(f"The cleanup snapshot for My Company fixture {run} is missing")
		return True
	backup = json.loads(stage.read_text(encoding="utf-8"))
	restore_settings(frappe.get_single(announcements.SETTINGS), backup["alerts"])
	announcements.invalidate()
	current_layout = layouts.get_layout(company_workspace.WORKSPACE, layouts.PUBLIC)
	if current_layout:
		if backup["layout"] is not None:
			current_layout.db_set(
				{"definition": backup["layout"], "enabled": backup.get("layout_enabled", 1)},
				update_modified=False,
			)
		else:
			frappe.delete_doc(layouts.LAYOUT, current_layout.name, ignore_permissions=True)
	filters = {"headline": f"Company Draft {run}", "docstatus": 0, "owner": user}
	if draft := frappe.db.get_value(news.ARTICLE, filters, "name"):
		frappe.delete_doc(news.ARTICLE, draft, ignore_permissions=True)
	created = backup["records"]
	for doctype, name in reversed(created):
		if doctype == "Role":
			continue
		if doctype == "File":
			frappe.delete_doc(doctype, name, ignore_permissions=True)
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
	if any(doctype == "Global Search DocType" for doctype, _ in created):
		frappe.cache.hdel("global_search", "search_priorities")
	if frappe.local.site == "ci.test":
		frappe.clear_cache(doctype=company_workspace.EVENT)
		frappe.cache.delete_value("doctype_permission_map")
	stage.unlink()
	return True
