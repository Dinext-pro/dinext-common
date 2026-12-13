"""Synthetic workspace data for the Hub permission tests."""

import re
from uuid import uuid4

import frappe
from frappe.desk.utils import slug
from frappe.sessions import clear_sessions
from frappe.tests.ui_test_helpers import whitelist_for_tests
from frappe.utils import get_url
from frappe.utils.password import update_password

from dinext_common.setup.hub_catalog import register_hub_items


def _names(tag):
	if not re.fullmatch(r"[a-f0-9]{8}", tag):
		frappe.throw("Invalid Hub test identifier")
	base = f"Hub Access {tag}"
	return frappe._dict(
		tag=tag,
		catalog=f"{base} Catalog",
		workspace=f"{base} Destination",
		project=f"{base} Project",
		page=f"hub-page-{tag}",
		role=f"{base} Viewer",
		catalog_role=f"{base} Catalog Viewer",
		reader=f"hub-reader-{tag}@example.test",
		other=f"hub-other-{tag}@example.test",
	)


def _card(kind, target, label, **fields):
	return {
		"section": "Hub acceptance cards",
		"element_type": kind,
		"target": target,
		"label": label,
		"enabled": 1,
		**fields,
	}


def _create_workspace(title, **fields):
	return frappe.get_doc(
		doctype="Workspace", title=title, label=title, public=1, content="[]", **fields
	).insert(ignore_permissions=True)


@whitelist_for_tests(methods=["POST"])
def seed():
	frappe.only_for("System Manager")
	fixture = _names(uuid4().hex[:8])
	fixture.password = frappe.generate_hash(length=24) + "Ax3!"
	for role_name in (fixture.role, fixture.catalog_role):
		frappe.get_doc(doctype="Role", role_name=role_name, desk_access=1).insert(ignore_permissions=True)
	for user in (fixture.reader, fixture.other):
		roles = [{"role": fixture.catalog_role}]
		if user == fixture.reader:
			roles.append({"role": fixture.role})
		frappe.get_doc(
			doctype="User",
			email=user,
			first_name="Hub Acceptance",
			user_type="System User",
			send_welcome_email=0,
			follow_shared_documents=0,
			roles=roles,
		).insert(ignore_permissions=True)
		update_password(user, fixture.password)

	workspace = _create_workspace(fixture.workspace, roles=[{"role": fixture.role}])
	fixture.workspace_path = "/app/" + slug(workspace.title)
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	project = frappe.get_doc(
		doctype="Project",
		project_name=fixture.project,
		company=company,
		status="Open",
		naming_series="PROJ-.####",
	)
	project.name = fixture.project
	project.db_insert()
	frappe.share.add_docshare("Project", project.name, user=fixture.reader)

	page = frappe.get_doc(
		doctype="Page",
		name=fixture.page,
		page_name=fixture.page,
		title=fixture.page,
		module="Dinext Common",
		standard="No",
		roles=[{"role": fixture.role}],
	)
	page.db_insert()
	for role in page.roles:
		role.db_insert()

	frappe.get_doc(
		doctype="Dinext Workspace Settings",
		settings_name=fixture.catalog,
		roles=[{"role": fixture.catalog_role}],
	).insert(ignore_permissions=True)
	cards = [
		_card("Workspace", workspace.name, "Workspace card"),
		_card("Page", fixture.page, "Page card"),
		_card("URL", get_url(f"/app/{fixture.page}"), "Page URL card"),
		_card("URL", f"/app/project/{frappe.utils.data.quoted(project.name)}", "Project record card"),
		_card("URL", "https://example.test/hub-help", "External help"),
		_card("URL", "https://example.test/hub-restricted", "External role card", required_role=fixture.role),
		_card("Page", "hub-missing-page", "Missing target", section="Hub empty section"),
	]
	register_hub_items(cards, source_app="dinext_common", settings_name=fixture.catalog)
	template = frappe.get_doc("Custom HTML Block", "Dinext Hub")
	frappe.get_doc(
		doctype="Custom HTML Block",
		name=fixture.catalog,
		html=template.html.replace('data-settings-name="Dinext"', f'data-settings-name="{fixture.catalog}"'),
		script=template.script,
	).insert(ignore_permissions=True)
	content = frappe.as_json(
		[
			{
				"id": "test-hub",
				"type": "custom_block",
				"data": {"custom_block_name": fixture.catalog, "col": 12},
			}
		]
	)
	hub = _create_workspace(
		fixture.catalog, custom_blocks=[{"custom_block_name": fixture.catalog, "label": fixture.catalog}]
	)
	hub.db_set("content", content)
	fixture.catalog_path = "/app/" + slug(hub.title)
	for user in (fixture.reader, fixture.other):
		frappe.get_doc(doctype="Route History", user=user, route=f"Workspaces/{workspace.title}").db_insert()
	return fixture


@whitelist_for_tests(methods=["POST"])
def revoke(tag: str):
	fixture = _names(tag)
	if frappe.session.user != fixture.reader:
		frappe.only_for("System Manager")
	frappe.share.remove(
		"Project",
		fixture.project,
		fixture.reader,
		flags={"ignore_permissions": True, "ignore_share_permission": True},
	)
	user = frappe.get_doc("User", fixture.reader)
	user.flags.ignore_permissions = True
	user.remove_roles(fixture.role)
	frappe.clear_cache(user=fixture.reader)


@whitelist_for_tests(methods=["POST"])
def cleanup(tag: str):
	frappe.only_for("System Manager")
	fixture = _names(tag)
	frappe.db.delete("Route History", {"user": ("in", (fixture.reader, fixture.other))})
	for user in (fixture.reader, fixture.other):
		if frappe.db.exists("User", user):
			clear_sessions(user=user, force=True)
	for doctype, name in (
		("Workspace", fixture.catalog),
		("Workspace", fixture.workspace),
		("Custom HTML Block", fixture.catalog),
		("Dinext Workspace Settings", fixture.catalog),
		("Page", fixture.page),
		("Project", fixture.project),
		("User", fixture.reader),
		("User", fixture.other),
		("Role", fixture.role),
		("Role", fixture.catalog_role),
	):
		if frappe.db.exists(doctype, name):
			frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
