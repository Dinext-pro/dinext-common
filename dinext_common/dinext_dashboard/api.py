"""The dashboard API addresses a Workspace by name, never by client-supplied permissions."""

import json

import frappe
from frappe.desk.doctype.workspace.workspace import is_workspace_manager, new_page
from frappe.utils import cint

from . import layouts
from .composition import Dashboard, configuration, overlay
from .permissions import allowed_page, can_manage, require, visible_pages
from .registry import registry


def _lock(workspace):
	require(frappe.db.get_value("Workspace", workspace, "name", for_update=True))


@frappe.whitelist()
def get_dashboard(workspace, shared=0, recent_routes=None, patch=None, reset=0):
	context = Dashboard(workspace, shared=cint(shared), recent=recent_routes)
	return context.describe(frappe.parse_json(patch) if patch else {}, cint(reset))


@frappe.whitelist()
def get_catalog(workspace, shared=0, source=None):
	return Dashboard(workspace, shared=cint(shared)).catalog(source)


@frappe.whitelist(methods=["POST"])
def save_layout(workspace, revision, patch, shared=0, reset=0):
	_lock(workspace)
	context = Dashboard(workspace, shared=cint(shared))
	layouts.check_revision(revision, context.revision)
	layer, _ = context.apply(frappe.parse_json(patch), cint(reset))
	layouts.write(workspace, context.scope, layer)


@frappe.whitelist(methods=["POST"])
def set_enabled(workspace, enabled):
	_lock(workspace)
	page = allowed_page(workspace, visible_pages())
	require(can_manage(page) and workspace not in registry().pages)
	base = layouts.get_layout(workspace, layouts.PUBLIC)
	layouts.write(workspace, layouts.PUBLIC, layouts.changes(base), enabled=bool(cint(enabled)))


@frappe.whitelist(methods=["POST"])
def save_preset(workspace, title, definition, public=0, roles=None, preset=None, revision=None):
	public = bool(cint(public))
	require(not public or is_workspace_manager())
	scope = layouts.PUBLIC if public else frappe.session.user
	definition = frappe.parse_json(definition)
	layouts.validate(definition)
	layouts.validate({"title": title})
	require(title.strip() and not (set(definition) & (layouts.PLACING | {"preset"})))
	context = Dashboard(workspace)
	require(context.safe(definition))
	if public and definition.get("source"):
		require(context.pages[definition["source"]].public)
	if preset:
		require(frappe.db.get_value(layouts.PRESET, preset, "name", for_update=True))
		doc = frappe.get_doc(layouts.PRESET, preset)
		require(doc.scope_user == scope and preset in context.presets)
		layouts.check_revision(revision, str(doc.modified))
	else:
		doc = frappe.new_doc(layouts.PRESET)
	doc.scope_user, doc.title = scope, title
	doc.definition = json.dumps(definition, ensure_ascii=False)
	roles = frappe.parse_json(roles or "[]") if public else []
	require(isinstance(roles, list) and all(isinstance(role, str) for role in roles))
	doc.set("roles", [{"role": r} for r in dict.fromkeys(roles)])
	doc.save(ignore_permissions=True)
	return doc.name


@frappe.whitelist(methods=["POST"])
def create_dashboard(title, source=None, public=0, icon=None):
	"""Use Desk's own creation, including route conflicts, sequence and permission rules."""
	public = bool(cint(public))
	require(not public or is_workspace_manager())
	layouts.validate({"title": title, "icon": icon})
	require(title.strip() and len(title) <= 100 and '"' not in title)
	user = "" if public else frappe.session.user
	rows = {}
	if source:
		context = Dashboard(source, allow_native=True)
		require(not public or context.page.public)
		# Copy visible configurations, keeping links to the authorised sources and variants.
		active = overlay(context.defaults, context.layer)
		for key in context.widgets(context.layer):
			settings = configuration(active[key])
			if public and settings.get("preset"):
				require(context.presets[settings["preset"]].get("public"))
			rows[key] = settings
	else:
		visible_pages()
	doc = new_page(
		frappe.as_json(
			{
				"label": title if public else f"{title}-{user}",
				"title": title,
				"icon": icon or "dashboard",
				"content": "[]",
				"for_user": user,
				"public": int(public),
			}
		)
	)
	layouts.write(doc.name, layouts.PUBLIC, rows)
	return {"title": doc.title, "public": doc.public}


@frappe.whitelist()
def preview_widget(workspace, definition, shared=0, recent_routes=None):
	context = Dashboard(workspace, shared=cint(shared), recent=recent_routes)
	config = frappe.parse_json(definition)
	layouts.validate(config)
	row = context.safe(config)
	require(row)
	return row
