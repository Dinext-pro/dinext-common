"""Disposable records for the Cabinet and Team Desk acceptance scenarios."""

import os
import re
from datetime import date
from secrets import token_urlsafe

import frappe
from frappe.desk.doctype.notification_settings.notification_settings import create_notification_settings
from frappe.utils import add_days, getdate, now_datetime
from frappe.utils.password import remove_encrypted_password, update_password

from dinext_common.portal.cabinets.registry import CABINET, TEAM
from dinext_common.tests.portal_portrait_ui import attach_portrait

FIXTURE_DOCTYPES = (
	"HD Ticket",
	"HD Ticket Status",
	"HD Ticket Priority",
	"Event",
	"Calendar View",
	"Leave Application",
	"Leave Type",
	"Salary Slip",
	"Employee",
	"User Permission",
	"Company",
	"Holiday List",
)
READABLE = (
	"Employee", "Salary Slip", "Leave Type", "Leave Application", "Dinext Goal",
	"HD Ticket", "HD Ticket Status", "HD Ticket Priority", "Event", "Calendar View", "Kanban Board",
)


def guard():
	if frappe.local.site not in ("localhost", "ci.test") or os.getenv("DEV_SERVER") != "1":
		frappe.throw("Use the local or CI site for cabinet fixtures.", frappe.PermissionError)


def seed(portal_records=False, planning=False):
	guard()
	frappe.set_user("Administrator")
	key = frappe.generate_hash(length=9).lower()
	password = token_urlsafe(24)

	def add(doctype, suffix, **fields):
		name = "Северная Линия " + key + " " + suffix
		doc = frappe.get_doc({"doctype": doctype, "name": name, **fields})
		doc.db_insert()
		return name

	role = f"Cabinet access {key}"
	frappe.get_doc(doctype="Role", role_name=role).insert(ignore_permissions=True)
	for doctype in READABLE:
		if frappe.db.exists("DocType", doctype):
			permission = (
				"Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": doctype}) else "DocPerm"
			)
			frappe.get_doc(
				doctype=permission,
				parent=doctype,
				parenttype="DocType",
				parentfield="permissions",
				role=role,
				permlevel=0,
				read=1,
				# Native Event routes and the cabinet's New Leave Application shortcut need create access.
				create=int(doctype == "Event" or (doctype == "Leave Application" and (not portal_records or planning))),
				write=int(doctype == "Leave Application" and planning),
				report=int(doctype == "Employee" and portal_records),
				if_owner=int(doctype == "Event"),
			).db_insert()

	def user(first, last, suffix, workspace, language):
		email = f"cabinet-{key}-{suffix}@example.invalid"
		roles = [role, *[row.role for row in frappe.get_doc("Workspace", workspace).roles]]
		if portal_records and suffix in ("employee", "lead"):
			roles.append("Employee")
			if planning and suffix == "lead":
				roles.append("Leave Approver")
		doc = frappe.get_doc(
			doctype="User",
			name=email,
			email=email,
			first_name=first,
			last_name=last,
			full_name=f"{first} {last}",
			enabled=1,
			user_type="System User",
			send_welcome_email=0,
			language=language,
			roles=[{"role": name} for name in dict.fromkeys(roles)],
		)
		doc.db_insert()
		for assigned in doc.roles:
			assigned.db_insert()
		update_password(email, password)
		create_notification_settings(email)
		frappe.db.set_value("Notification Settings", email, "enable_email_notifications", 0)
		return email

	lead_user = user("Антон", "Волков", "lead", TEAM, "en" if portal_records else "ru")
	employee_user = user("Елена", "Морозова", "employee", CABINET, "en")
	peer_user = user("Юлия", "Ковалева", "peer", CABINET, "en")
	now = getdate()
	holidays = None
	calendar_view = None
	if portal_records:
		holidays = add(
			"Holiday List",
			"Праздничные дни",
			holiday_list_name=f"Северная Линия {key} Праздничные дни",
			from_date=date(now.year, 1, 1),
			to_date=date(now.year, 12, 31),
		)
		calendar_view = add(
			"Calendar View",
			"Календарь отпусков",
			reference_doctype="Leave Application",
			subject_field="employee_name",
			start_date_field="from_date",
			end_date_field="to_date",
			all_day=1,
		)
	company = add(
		"Company",
		"Компания",
		company_name=f"Северная Линия {key}",
		abbr=key[:5],
		default_currency="RUB",
		default_holiday_list=holidays,
	)

	for index, account in enumerate((lead_user, employee_user, peer_user), 1):
		add(
			"User Permission",
			f"Доступ {index}",
			user=account,
			allow="Company",
			for_value=company,
			apply_to_all_doctypes=1,
		)
		frappe.clear_cache(user=account)

	def employee(first, last, reports=None, linked=None, status="Active"):
		return add(
			"Employee",
			last,
			first_name=first,
			last_name=last,
			employee_name=f"{first} {last}",
			date_of_joining=date(2024, 5, 13),
			company=company,
			reports_to=reports,
			user_id=linked,
			status=status,
		)

	lead = employee("Антон", "Волков", linked=lead_user)
	own = employee("Елена", "Морозова", reports=lead, linked=employee_user)
	descendant = employee("Назар", "Анисимов", reports=own)
	peer = employee("Юлия", "Ковалева", linked=peer_user)
	inactive = employee("Иван", "Лебедев", reports=lead, status="Left")
	if not planning:
		for person in (lead, own):
			attach_portrait(person, key)
	day1 = date(now.year, now.month, 2)
	for person, amount in ((own, 120000), (peer, 177000)):
		add(
			"Salary Slip",
			person.split()[-1] + " Расчётный листок",
			employee=person,
			company=company,
			start_date=day1,
			end_date=add_days(day1, 14),
			gross_pay=amount,
			net_pay=amount,
			currency="RUB",
			docstatus=1,
			status="Submitted",
		)

	leave_type = add("Leave Type", "Оплачиваемый отпуск", leave_type_name=f"Оплачиваемый отпуск {key}")
	for index, person in enumerate((own, own, descendant, peer, inactive)):
		from_date = add_days(now, index * 3)
		add(
			"Leave Application",
			f"Отпуск {index}",
			company=company,
			employee=person,
			employee_name=frappe.db.get_value("Employee", person, "employee_name"),
			status="Approved",
			docstatus=1,
			leave_type=leave_type,
			from_date=from_date,
			to_date=add_days(from_date, 1),
		)
	# Only the legacy cabinet needs an unmanaged open request. A new company on a
	# configured site must have no open requests before installing its override.
	if not planning:
		add(
			"Leave Application",
			"Отпуск на согласовании",
			company=company,
			employee=own,
			employee_name="Елена Морозова",
			leave_approver=lead_user,
			status="Open",
			docstatus=0,
			leave_type=leave_type,
			from_date=day1,
			to_date=day1,
			total_leave_days=1,
		)
	event = None if planning else add(
		"Event",
		"Встреча по кадровому порталу",
		subject="Встреча по кадровому порталу",
		description="<p>Обсуждение кадрового портала</p>",
		owner=employee_user,
		creation=now_datetime(),
		event_type="Private",
		event_category="Meeting",
		status="Open",
		starts_on=now,
		all_day=1,
	)

	tickets = []
	if not planning and frappe.db.exists("DocType", "HD Ticket"):
		for subject, color in [
			("Доступ в кадровый кабинет", "Teal"),
			("Уведомления портала", "Green"),
		]:
			label = f"Северная Линия {key} {color}"
			status = add(
				"HD Ticket Status",
				color,
				label_agent=label,
				color=color,
				category="Open",
				enabled=1,
			)
			priority = add("HD Ticket Priority", f"Priority {color}", level="Low")
			name = add(
				"HD Ticket",
				subject,
				status=status,
				priority=priority,
				raised_by=employee_user,
				subject=subject,
				opening_date=now,
			)
			tickets.append({
				"name": name, "subject": subject, "status": label, "value": status,
				"color": color, "priority": priority,
			})
		add(
			"HD Ticket",
			"Печать корреспонденции",
			status="Open",
			raised_by=peer_user,
			subject="Печать корреспонденции",
			opening_date=now,
		)

	if portal_records and not planning:
		from dinext_common.portal import staff_records

		previous = frappe.db.get_global(staff_records.DEFAULT_KEY)
		frappe.cache.set_value(f"cabinet_portal_fixture:{key}", {"previous": previous})
		frappe.db.set_global(staff_records.DEFAULT_KEY, frappe.as_json({
			**(staff_records.settings() or {}), "enabled": True,
		}))
	if planning:
		from dinext_common.portal import leave_setup

		frappe.db.set_value("Employee", own, "leave_approver", lead_user)
		frappe.db.set_value("Leave Type", leave_type, {"is_lwp": 1, "include_holiday": 1})
		leave_setup.configure(company, [leave_type])
	frappe.db.commit()
	for doctype in READABLE:
		if frappe.db.exists("DocType", doctype):
			frappe.clear_cache(doctype=doctype)
	return {
		"key": key,
		"lead": lead_user,
		"employee": employee_user,
		"employee_doc": own,
		"leave_type": leave_type,
		"calendar_view": calendar_view,
		"company": company,
		"password": password,
		"tickets": tickets,
		"event": event,
		"portrait": frappe.db.get_value("Employee", own, "image"),
		"year": now.year,
		"today": now.isoformat(),
	}


def _cleanup_planning(key):
	from dinext_common.portal import leave
	from dinext_common.tests.ui_test_helpers import _delete_tasks_for

	company = f"Северная Линия {key} Компания"
	profiles = leave.profiles(for_update=True)
	config = profiles.pop(company, None)
	if not config:
		return
	# A scoped fixture on a provisioned site temporarily excludes its company
	# from the site notification. Keep all other conditions intact.
	if default := profiles.get(leave.SITE):
		from dinext_common.portal.leave_setup import company_exclusion

		rule = frappe.get_doc("Notification", default["reminder"], for_update=True)
		prefix = company_exclusion(company) + "("
		if rule.condition and rule.condition.startswith(prefix) and rule.condition.endswith(")"):
			rule.condition = rule.condition[len(prefix):-1]
			rule.save()
	frappe.db.set_global(leave.CONFIG, frappe.as_json(profiles))
	names = frappe.get_all(leave.DOCTYPE, filters={"company": company}, pluck="name")
	if names:
		_delete_tasks_for(leave.DOCTYPE, names)
		for dt in ("Workflow Document Context", "Workflow Process", "Comment"):
			frappe.db.delete(dt, {"reference_doctype": leave.DOCTYPE, "reference_name": ["in", names]})
		frappe.db.delete("DocShare", {"share_doctype": leave.DOCTYPE, "share_name": ["in", names]})
		frappe.db.delete("Attendance", {"company": company, "leave_application": ["in", names]})
		frappe.db.delete("Leave Ledger Entry", {"company": company, "transaction_name": ["in", names]})
		frappe.db.delete("PWA Notification", {
			"reference_document_type": leave.DOCTYPE, "reference_document_name": ["in", names],
		})
		frappe.db.delete(leave.DOCTYPE, {"company": company})
	frappe.delete_doc("Notification", config["reminder"], force=True)
	frappe.delete_doc("Workflow", config["workflow"], force=True)


def advance_notice(key):
	"""Move the test threshold without changing the shared site clock."""
	guard()
	if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9]{9}", key):
		raise frappe.PermissionError
	from dinext_common.portal import leave

	company = f"Северная Линия {key} Компания"
	config = leave.policy(company)
	notice = frappe.get_doc("Notification", config.reminder)
	notice.days_in_advance = 15
	notice.save()
	leave.reconcile_company(company, config)
	leave.reconcile_company(company, config)
	frappe.db.commit()
	return True


def cleanup(key):
	guard()
	if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9]{9}", key):
		frappe.throw("Invalid cabinet fixture.")
	frappe.set_user("Administrator")
	_cleanup_planning(key)
	cache_key = f"cabinet_portal_fixture:{key}"
	if (state := frappe.cache.get_value(cache_key)) is not None:
		from dinext_common.portal import staff_records

		frappe.db.set_global(staff_records.DEFAULT_KEY, state["previous"])
		frappe.cache.delete_value(cache_key)
	role = f"Cabinet access {key}"
	from frappe.sessions import clear_sessions

	for name in frappe.get_all("File", filters={
		"attached_to_doctype": "Employee",
		"attached_to_name": ("like", f"Северная Линия {key} %"),
	}, pluck="name"):
		frappe.delete_doc("File", name, ignore_permissions=True)
	for doctype in FIXTURE_DOCTYPES:
		if frappe.db.exists("DocType", doctype):
			frappe.db.delete(doctype, {"name": ["like", f"Северная Линия {key} %"]})
			frappe.clear_cache(doctype=doctype)
	for suffix in ("lead", "employee", "peer"):
		user = f"cabinet-{key}-{suffix}@example.invalid"
		if frappe.db.exists("User", user):
			clear_sessions(user, force=True)
			frappe.db.delete("Dinext Dashboard Layout", {"scope_user": user})
			for doctype in ("Has Role", "Notification Type Preference", "Notification Subscribed Document"):
				frappe.db.delete(doctype, {"parent": user})
			frappe.db.delete("Notification Settings", {"name": user})
			remove_encrypted_password("User", user)
			frappe.db.delete("User", {"name": user})
			frappe.clear_document_cache("Notification Settings", user)
			frappe.clear_cache(user=user)
	for table in ("DocPerm", "Custom DocPerm"):
		frappe.db.delete(table, {"role": role})
	if frappe.db.exists("Role", role):
		frappe.db.delete("Role", {"name": role})
	for doctype in READABLE:
		frappe.clear_cache(doctype=doctype)
	frappe.cache.delete_value("doctype_permission_map")
	frappe.db.commit()
	return True
