"""Isolated records for the organization chart acceptance tests."""
import json
import os
import re
from secrets import token_urlsafe

import frappe
from frappe.sessions import clear_sessions

CACHE_PREFIX = "organization-chart-test:"


def check_site():
	if (
		frappe.local.site not in {"localhost", "ci.test"}
		or os.getenv("DEV_SERVER") != "1"
		or not (frappe.conf.developer_mode or frappe.conf.allow_tests)
	):
		frappe.throw("Use the local or CI development site for the organization chart fixture", frappe.PermissionError)


def seed(widgets=False):
	check_site()
	run = frappe.generate_hash(length=9).lower()
	created = []

	def add(doctype, suffix, **fields):
		name = f"Organization Chart {run} {suffix}"
		# Keep the disposable fixtures independent of accounting setup and document hooks.
		doc = frappe.get_doc({"doctype": doctype, "name": name, **fields})
		doc.db_insert()
		created.append((doctype, name))
		return name

	company = add("Company", "Company", company_name=f"Организация {run}", abbr=run[:5], default_currency="USD")
	other = add("Company", "Subsidiary", company_name=f"Дочерняя компания {run}",
		parent_company=company, abbr=run[-5:], default_currency="USD")
	north = add("Branch", "North", branch=f"Северный филиал {run}")
	south = add("Branch", "South", branch=f"Южный филиал {run}")
	division = add("Department", "Division", department_name=f"Управление {run}", company=company, is_group=1)
	team = add("Department", "Team", department_name=f"Служба {run}", parent_department=division, company=company)
	unit = add("Department", "Office", department_name=f"Региональный отдел {run}", company=other)
	analyst = add("Designation", "Analyst", designation_name=f"Аналитик {run}")
	manager = add("Designation", "Manager", designation_name=f"Руководитель {run}")

	def employee(suffix, full_name, employer, department, designation, branch=None, reports_to=None):
		return add("Employee", suffix, first_name=full_name.split()[0], employee_name=full_name,
			company=employer, branch=branch, department=department, status="Active",
			designation=designation, reports_to=reports_to, date_of_joining="2026-01-12")

	lead = employee("Lead", "Олег Антонов", company, team, manager, north)
	alina = employee("Alina", "Алина Сафронова", company, team, analyst, north, lead)
	vera = employee("Vera", "Вера Третьякова", company, team, analyst, south, lead)
	hidden = employee("Nikolay", "Николай Павлов", other, unit, analyst, south, vera)

	password = token_urlsafe(27)
	readers = {}
	# Local Desk notifications can require a site-specific Event reader role at login.
	calendar_role = os.environ.get("DINEXT_MY_COMPANY_TEST_EVENT_ROLE")
	# Sales User grants the test readers access to Company names and Designation.
	roles = ("HR Manager", "Sales User", calendar_role)
	for label, employers in (("viewer", (company, other)), ("restricted", (company,))):
		email = f"organization-chart-{run}-{label}@example.invalid"
		frappe.get_doc({
			"doctype": "User", "email": email, "first_name": "Сотрудник", "language": "ru" if label == "restricted" else "en",
			"user_type": "System User", "send_welcome_email": 0, "new_password": password,
			"roles": [{"role": role} for role in roles if role],
		}).insert(ignore_permissions=True)
		readers[label] = email
		created.append(("User", email))
		for employer in employers:
			permission = frappe.get_doc({
				"doctype": "User Permission", "user": email, "allow": "Company",
				"for_value": employer, "apply_to_all_doctypes": 1, "hide_descendants": 1,
			}).insert(ignore_permissions=True)
			created.append(("User Permission", permission.name))

	if widgets:
		from frappe.utils import getdate
		from dinext_common.dinext_dashboard import layouts, shared_settings

		# These permissions apply only to the dimensions, not to Employee.
		for doctype, value in (("Branch", north), ("Department", team), ("Designation", manager)):
			permission = frappe.get_doc(
				doctype="User Permission", user=readers["restricted"], allow=doctype, for_value=value,
				apply_to_all_doctypes=0, applicable_for=doctype, hide_descendants=1,
			).insert(ignore_permissions=True)
			created.append(("User Permission", permission.name))
		frappe.db.set_value("Employee", lead, "user_id", readers["viewer"])
		frappe.db.set_value("Employee", alina, "date_of_joining", getdate())
		promotion = add("Employee Promotion", "Promotion", employee=alina, company=company,
			promotion_date=getdate(), docstatus=1)
		add("Employee Property History", "Property", parent=promotion, parenttype="Employee Promotion",
			parentfield="promotion_details", idx=1, fieldname="designation", property="Designation",
			current=analyst, new=manager)
		title = f"Chart Widgets {run}"
		page = frappe.get_doc(doctype="Workspace", title=title, label=title, public=1, content="[]",
			roles=[{"role": "HR Manager"}]).insert(ignore_permissions=True)
		created.append(("Workspace", page.name))
		readers["workspace"] = page.name
		rows = {"user-team": {"kind": "portal_team_directory", "w": 6, "h": 8}}
		for kind, level in (("portal_new_colleagues", "branch"), ("portal_new_appointments", "department")):
			rows["user-" + level] = {
				"kind": kind, "w": 6, "h": 6,
				shared_settings.KEY: {
					"kind": kind, "disabled": False, "roles": ["HR Manager"],
					"options": json.dumps({"days": 7, "node_types": [level]}),
				},
			}
		layouts.write(page.name, layouts.PUBLIC, rows)
	frappe.cache.set_value(CACHE_PREFIX + run, created, expires_in_sec=3600)
	frappe.db.commit()
	return {
		"run": run, "password": password, **readers, "company": company, "other": other,
		"north": north, "south": south, "division": division, "team": team, "analyst": analyst, "manager": manager,
		"lead": lead, "alina": alina, "vera": vera, "hidden": hidden,
	}

def fixture_records(run):
	check_site()
	if not isinstance(run, str) or not re.fullmatch(r"[a-z0-9]{9}", run):
		frappe.throw("Invalid organization chart fixture identifier")
	prefix = f"Organization Chart {run} "
	records = []
	workspace = f"Chart Widgets {run}"
	if frappe.db.exists("Workspace", workspace):
		records.append(("Workspace", workspace))
	for dt, suffixes in (
		("Company", ("Company", "Subsidiary")),
		("Branch", ("North", "South")),
		("Department", ("Division", "Team", "Office")),
		("Designation", ("Analyst", "Manager")),
		("Employee", ("Lead", "Alina", "Vera", "Nikolay")),
		("Employee Promotion", ("Promotion",)),
		("Employee Property History", ("Property",)),
	):
		records.extend((dt, prefix + name) for name in suffixes)
	for label in ("viewer", "restricted"):
		user = f"organization-chart-{run}-{label}@example.invalid"
		records.append(("User", user))
		for permission in frappe.get_all(
			"User Permission", filters={"user": user, "for_value": ["like", prefix + "%"]},
			pluck="name",
		):
			records.append(("User Permission", permission))
	return records


def cleanup(run):
	check_site()
	created = frappe.cache.get_value(CACHE_PREFIX + run) or fixture_records(run)
	# User deletion touches shared tables on the development site.
	for attempt in range(2):
		try:
			delete_fixture_records(created)
			frappe.db.commit()
			break
		except (frappe.QueryTimeoutError, frappe.QueryDeadlockError):
			frappe.db.rollback()
			if attempt:
				raise

	frappe.cache.delete_value(CACHE_PREFIX + run)
	return True


def delete_fixture_records(created):
	for doctype, name in reversed(created):
		if doctype in ("User", "User Permission", "Workspace"):
			if doctype == "User":
				clear_sessions(name, force=True)
			if frappe.db.exists(doctype, name):
				frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
		else:
			frappe.db.delete(doctype, {"name": name})
		frappe.clear_document_cache(doctype, name)
