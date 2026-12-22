"""Synthetic Workspace rows for dashboard sidebar acceptance."""

import frappe
from frappe.desk.doctype.workspace.workspace import new_page
from frappe.desk.utils import slug
from frappe.sessions import clear_sessions
from frappe.utils.password import update_password

from dinext_common.tests import workspace_hub_access_ui as hub


def _menu(tag):
	fixture = hub._names(tag)
	return frappe._dict(
		viewer=f"dashboard-sidebar-viewer-{tag}@example.test",
		public=[f"{fixture.catalog} Menu {n}" for n in (1, 2)],
		owner_pages=[f"{fixture.catalog} Personal {n}" for n in (1, 2)],
		manager_pages=[f"{fixture.catalog} Manager {n}" for n in (1, 2, 3)],
	)


def _add_entry(title, owner="", parent=""):
	new_page(
		frappe.as_json(
			{
				"title": title,
				"label": f"{title}-{owner}" if owner else title,
				"content": "[]",
				"public": int(not owner),
				"for_user": owner,
				"parent_page": parent,
			}
		)
	)


def seed():
	fixture = hub.seed()
	fixture.update(_menu(fixture.tag))
	frappe.get_doc(
		doctype="User",
		email=fixture.viewer,
		first_name="Dashboard Sidebar Acceptance",
		user_type="System User",
		send_welcome_email=0,
		follow_shared_documents=0,
		roles=[{"role": fixture.catalog_role}],
	).insert(ignore_permissions=True)
	update_password(fixture.viewer, fixture.password)
	hub.grant_workspace_manager(fixture.tag)
	for title in fixture.public:
		_add_entry(title)
	for title in fixture.owner_pages:
		_add_entry(title, fixture.reader)
	for title in fixture.manager_pages[:2]:
		_add_entry(title, fixture.other)
	_add_entry(fixture.manager_pages[2], fixture.other, fixture.manager_pages[0])
	fixture.native_path = "/app/" + slug(fixture.public[0])
	return fixture


def cleanup(tag: str):
	frappe.only_for("System Manager")
	fixture = hub._names(tag)
	menu = _menu(tag)
	for titles, owner in (
		(menu.public, ""),
		(menu.owner_pages, fixture.reader),
		(menu.manager_pages, fixture.other),
	):
		for title in reversed(titles):
			name = frappe.db.get_value(
				"Workspace", {"title": title, "for_user": owner, "public": int(not owner)}
			)
			if name:
				frappe.delete_doc("Workspace", name, ignore_permissions=True, force=True)
	frappe.db.delete("Route History", {"user": menu.viewer})
	if frappe.db.exists("User", menu.viewer):
		clear_sessions(user=menu.viewer, force=True)
		frappe.delete_doc("User", menu.viewer, ignore_permissions=True, force=True)
	return hub.cleanup(tag)
