"""The dashboard API addresses a Workspace by name, never by client-supplied permissions."""

import json

import frappe
from frappe.desk.doctype.workspace.workspace import is_workspace_manager, new_page
from frappe.utils import cint

from . import layouts, restrictions, shared_settings, transfer
from .composition import Dashboard
from .permissions import allowed_page, can_manage, require, visible_pages
from .providers.snapshot import capture
from .registry import registry


def _lock(workspace):
	require(frappe.db.get_value("Workspace", workspace, "name", for_update=True))


@frappe.whitelist(methods=["POST"])
def export_dashboard(workspace):
	return transfer.export(workspace)


@frappe.whitelist(methods=["POST"])
def preview_dashboard_import(workspace, package, title=None, replace=0):
	return transfer.plan(workspace, package, title, replace).preview()


@frappe.whitelist(methods=["POST"])
def import_dashboard(workspace, package, revision, title=None, replace=0, confirm=0):
	transfer.authorize()
	if cint(replace):
		_lock(workspace)
	return transfer.plan(workspace, package, title, replace).apply(revision, confirm)


@frappe.whitelist()
def get_dashboard(
	workspace,
	shared=0,
	recent_routes=None,
	patch=None,
	reset=0,
	include_records=0,
	include_source_settings=0,
	include_published_content=0,
):
	changes = frappe.parse_json(patch) if patch else {}
	reset = cint(reset)
	context = Dashboard(
		workspace,
		shared=cint(shared),
		recent=recent_routes,
		include_source_settings=cint(include_source_settings),
		include_published_content=bool(cint(include_published_content) and not changes and not reset),
	)
	result = context.describe(changes, reset)
	if cint(include_records) and not context.restrictions.lock_add:
		result["records"] = list(context.records.entries())
	return result


@frappe.whitelist()
def get_catalog(workspace, shared=0, source=None, include_records=1):
	context = Dashboard(workspace, shared=cint(shared), catalog_only=True)
	return context.catalog(source, include_records=cint(include_records))


@frappe.whitelist(methods=["POST"])
def save_layout(workspace, revision, patch, shared=0, reset=0):
	_lock(workspace)
	context = Dashboard(workspace, shared=cint(shared))
	layouts.check_revision(revision, context.revision)
	layer, _ = context.apply(frappe.parse_json(patch), cint(reset))
	rows = restrictions.for_storage(context, layer)
	require(len(rows) <= 1000)
	layouts.write(workspace, context.scope, rows)


@frappe.whitelist(methods=["POST"])
def set_dashboard_restrictions(workspace, values, revision):
	_lock(workspace)
	page = allowed_page(workspace, visible_pages())
	require(page.get("dinext_dashboard") and restrictions.can_configure(page))
	values = frappe.parse_json(values)
	require(isinstance(values, dict) and set(values) == set(restrictions.FIELDS))
	require(all(type(value) in (bool, int) and value in (0, 1) for value in values.values()))
	base = layouts.get_layout(workspace, layouts.PUBLIC)
	layouts.check_revision(revision, restrictions.settings(base)["revision"])
	doc = layouts.write(workspace, layouts.PUBLIC, layouts.changes(base), restrictions=values)
	return restrictions.settings(doc)


@frappe.whitelist(methods=["POST"])
def set_enabled(workspace, enabled):
	_lock(workspace)
	page = allowed_page(workspace, visible_pages())
	apps = registry()
	require(can_manage(page) and workspace not in apps.pages)
	base = layouts.get_layout(workspace, layouts.PUBLIC)
	enabled = bool(cint(enabled))
	baseline = layouts.snapshot(base)
	if enabled and baseline is None:
		baseline = capture(workspace, apps)
	layouts.write(workspace, layouts.PUBLIC, layouts.changes(base), enabled=enabled, baseline=baseline)


@frappe.whitelist(methods=["POST"])
def save_preset(workspace, title, definition, public=0, roles=None, preset=None, revision=None):
	public = bool(cint(public))
	require(not public or is_workspace_manager())
	scope = layouts.PUBLIC if public else frappe.session.user
	definition = frappe.parse_json(definition)
	layouts.validate(definition)
	require(not layouts.SHARED_FIELDS.intersection(definition))
	layouts.validate({"title": title})
	require(title.strip() and not (set(definition) & (layouts.PLACING | {"preset"})))
	context = Dashboard(workspace)
	row = context.safe(definition, preview=True)
	require(row)
	if context.registry.types.get(row["kind"], {}).get("configure_role"):
		definition = shared_settings.appearance(definition)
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
		for key, item in context.widgets(context.layer).items():
			settings = item["settings"]
			if context.registry.types.get(item["kind"], {}).get("configure_role"):
				settings = shared_settings.appearance(settings)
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
	layouts.write(doc.name, layouts.PUBLIC, rows, baseline={"blocks": [], "tables": {}})
	return {"title": doc.title, "public": doc.public}


@frappe.whitelist()
def preview_widget(workspace, definition, shared=0, recent_routes=None, include_source_settings=0):
	context = Dashboard(
		workspace,
		shared=cint(shared),
		recent=recent_routes,
		include_source_settings=cint(include_source_settings),
	)
	config = frappe.parse_json(definition)
	layouts.validate(config)
	row = context.safe(config, preview=True)
	require(row)
	return row
