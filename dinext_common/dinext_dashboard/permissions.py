"""Use the installed Desk handlers, including site-specific visibility restrictions."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.desk.doctype.workspace.workspace import is_workspace_manager


def require(ok):
	if not ok:
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def desk_method(name, **kwargs):
	method = frappe.override_whitelisted_method("frappe.desk.desktop." + name)
	return frappe.get_attr(method)(**kwargs)


def visible_pages():
	require(
		frappe.session.user != "Guest"
		and frappe.get_cached_value("User", frappe.session.user, "user_type") == "System User"
	)
	return {row["name"]: frappe._dict(row) for row in desk_method("get_workspace_sidebar_items")["pages"]}


def allowed_page(name, pages):
	from dinext_common.infosec.workspace import check_desktop_page_access

	page = pages.get(name)
	require(page and (page.public or page.for_user == frappe.session.user))
	require(frappe.has_permission("Workspace", "read", doc=frappe.get_cached_doc("Workspace", name)))
	check_desktop_page_access({"name": name})
	return page


def can_manage(page):
	return bool(
		(is_workspace_manager() if page.public else page.for_user == frappe.session.user)
		and frappe.has_permission("Workspace", "write", doc=page.name)
	)


def with_roles(roles):
	return not roles or bool(set(roles).intersection(frappe.get_roles()))
