# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import json

import frappe

DINEXT_WORKSPACE = "Dinext"
SETTINGS_WORKSPACE = "Settings"
LEGACY_SETTINGS_WORKSPACE = "Настройки"
SETTINGS_CHILDREN = ("Integrations", "Tools", "Users", "Build", "Website")
SETTINGS_CHILDREN_HOOK = "dinext_settings_workspace_children"
DINEXT_APP_PREFIX = "dinext_"
DINEXT_MODULE = "Dinext Common"
SETTINGS_ROLES = ("System Manager", "Workspace Manager")
REPLACED_WORKSPACES = ("Home",)
DINEXT_DOCUMENTATION_CARD = {
	"section": "Help",
	"element_type": "URL",
	"target": "https://docs.dinext.ru",
	"label": "Documentation",
	"description": "Guides and reference material for working with Dinext.",
	"icon": "help",
}
MY_APPROVALS_WORKSPACE = "My Approvals"
MY_APPROVALS_ICON = "es-line-success"
MY_APPROVALS_CARD = {
	"section": "My Work",
	"element_type": "Workspace",
	"target": MY_APPROVALS_WORKSPACE,
	"label": MY_APPROVALS_WORKSPACE,
	"description": "Personal queue, history and approval monitoring.",
	"icon": MY_APPROVALS_ICON,
}


def omit_replaced_workspaces(pages):
	"""Drop ERPNext Home (and later replacements) from Desk sidebar payloads."""
	if not isinstance(pages, (list, tuple)):
		return pages

	omitted = set(REPLACED_WORKSPACES)
	kept = []
	for page in pages:
		name = _workspace_page_field(page, "name")
		title = _workspace_page_field(page, "title")
		if name in omitted or title in omitted:
			continue
		kept.append(page)
	return kept


def _workspace_page_field(page, key: str) -> str:
	if isinstance(page, dict):
		return page.get(key) or ""
	return getattr(page, key, None) or ""


@frappe.whitelist()
def get_workspace_sidebar_items():
	"""Return sidebar pages without replaced workspaces such as Home."""
	from frappe.desk.desktop import get_workspace_sidebar_items as original

	from dinext_common.dinext_dashboard.registry import enabled_pages

	payload = original() or {}
	payload["pages"] = filter_workspace_navigation(payload.get("pages") or [])
	enabled = enabled_pages()
	for page in payload["pages"]:
		if page.get("name") in enabled:
			page["dinext_dashboard"] = True
	return payload


@frappe.whitelist()
def get_optional_kanban_boards(doctype: str):
	"""Keep the Desk view switcher usable when it has no readable boards."""
	from frappe.desk.doctype.kanban_board.kanban_board import get_kanban_boards

	message_count = len(frappe.local.message_log)
	previous_error = frappe.flags.error_message
	try:
		return get_kanban_boards(doctype)
	except frappe.PermissionError:
		del frappe.local.message_log[message_count:]
		frappe.flags.error_message = previous_error
		return []


def _can_see_approval_control():
	from dinext_common.workflow_approval.permissions import get_monitorable_workflows

	return "System Manager" in frappe.get_roles() or bool(get_monitorable_workflows())


def _is_approval_control_block(block):
	return block.get("id", "").startswith("control-")


def filter_workspace_navigation(pages):
	"""Filter Desk workspace navigation and permission-sensitive content."""
	from dinext_common.dinext_dashboard.providers.access import HubAccess, HubTarget
	from dinext_common.infosec.workspace import WORKSPACE, can_open_workspace

	pages = omit_replaced_workspaces(pages)
	if any(_workspace_page_field(page, "name") == WORKSPACE for page in pages) and not can_open_workspace():
		pages = [page for page in pages if _workspace_page_field(page, "name") != WORKSPACE]

	access = HubAccess()
	pages = [
		page
		for page in pages
		if access.allows_target(HubTarget("Workspace", _workspace_page_field(page, "name")))
	]
	if not any(_workspace_page_field(page, "name") == MY_APPROVALS_WORKSPACE for page in pages):
		return pages
	if _can_see_approval_control():
		return pages

	result = []
	for page in pages:
		if _workspace_page_field(page, "name") == MY_APPROVALS_WORKSPACE and page.get("content"):
			blocks = json.loads(page["content"])
			page = {
				**page,
				"content": json.dumps([block for block in blocks if not _is_approval_control_block(block)]),
			}
		result.append(page)
	return result


def preserve_approval_control_blocks(doc, method=None):
	"""Retain blocks hidden from a Workspace Manager's layout editor."""
	if doc.name != MY_APPROVALS_WORKSPACE:
		return
	previous = doc.get_doc_before_save()
	if not previous or doc.content == previous.content or _can_see_approval_control():
		return
	before = json.loads(previous.content or "[]")
	after = json.loads(doc.content or "[]")
	if any(_is_approval_control_block(block) for block in after):
		return
	visible_ids = {block.get("id") for block in after}
	hidden_before = {}
	trailing = []
	for block in before:
		if _is_approval_control_block(block):
			trailing.append(block)
		elif trailing and block.get("id") in visible_ids:
			hidden_before[block["id"]] = trailing
			trailing = []
	if hidden_before or trailing:
		restored = []
		for block in after:
			restored.extend(hidden_before.get(block.get("id"), ()))
			restored.append(block)
		doc.content = json.dumps([*restored, *trailing], ensure_ascii=False)



def get_settings_children() -> tuple[str, ...]:
	"""Built-in Settings children plus names from hook dinext_settings_workspace_children."""
	extra: list[str] = []
	for value in frappe.get_hooks(SETTINGS_CHILDREN_HOOK) or []:
		if isinstance(value, (list, tuple)):
			extra.extend(str(item) for item in value if item)
		elif value:
			extra.append(str(value))
	return tuple(dict.fromkeys((*SETTINGS_CHILDREN, *extra)))


def configure_workspace_menu() -> None:
	"""Hide public non-Dinext workspaces and build the Dinext menu."""
	migrate_legacy_settings_workspace()
	ensure_dinext_roots()
	hide_non_dinext_workspaces()
	nest_settings_children()
	frappe.clear_cache()


def ensure_dinext_roots() -> None:
	for title, icon, sequence_id in (
		(DINEXT_WORKSPACE, "organization", 1.0),
		(SETTINGS_WORKSPACE, "setting", 2.0),
	):
		_ensure_public_workspace(title=title, icon=icon, sequence_id=sequence_id)


def migrate_legacy_settings_workspace() -> None:
	"""Rename the former Russian root before ensuring the English replacement."""
	if not frappe.db.exists("Workspace", LEGACY_SETTINGS_WORKSPACE):
		return

	if frappe.db.exists("Workspace", SETTINGS_WORKSPACE):
		frappe.delete_doc("Workspace", LEGACY_SETTINGS_WORKSPACE, force=True, ignore_permissions=True)
		return

	frappe.rename_doc("Workspace", LEGACY_SETTINGS_WORKSPACE, SETTINGS_WORKSPACE, force=True)


def hide_non_dinext_workspaces() -> None:
	dinext_modules = set(
		frappe.get_all(
			"Module Def",
			filters={"app_name": ["like", f"{DINEXT_APP_PREFIX}%"]},
			pluck="name",
		)
	)

	workspaces = frappe.get_all(
		"Workspace",
		filters={"public": 1},
		fields=["name", "is_hidden", "for_user", "module"],
	)

	from dinext_common.dinext_dashboard.registry import enabled_pages

	managed = enabled_pages()
	keep_visible = set(get_settings_children())
	for workspace in workspaces:
		if workspace.for_user or workspace.name == MY_APPROVALS_WORKSPACE or workspace.name in managed:
			continue

		if workspace.name in keep_visible:
			if workspace.is_hidden:
				frappe.db.set_value(
					"Workspace",
					workspace.name,
					"is_hidden",
					0,
					update_modified=False,
				)
			continue

		if workspace.module not in dinext_modules and not workspace.is_hidden:
			frappe.db.set_value(
				"Workspace",
				workspace.name,
				"is_hidden",
				1,
				update_modified=False,
			)


def nest_settings_children() -> None:
	for name in get_settings_children():
		if not frappe.db.exists("Workspace", name):
			continue

		values = frappe.db.get_value(
			"Workspace",
			name,
			["parent_page", "is_hidden", "public"],
			as_dict=True,
		)
		updates = {}
		if values.parent_page != SETTINGS_WORKSPACE:
			updates["parent_page"] = SETTINGS_WORKSPACE
		if values.is_hidden:
			updates["is_hidden"] = 0
		if not values.public:
			updates["public"] = 1

		if updates:
			frappe.db.set_value("Workspace", name, updates, update_modified=False)


def set_default_workspace_for_new_user(doc, method=None) -> None:
	"""Assign Dinext as default workspace for newly created users."""
	if doc.default_workspace:
		return

	if not frappe.db.exists("Workspace", DINEXT_WORKSPACE):
		return

	doc.db_set("default_workspace", DINEXT_WORKSPACE, update_modified=False)


def _ensure_public_workspace(*, title: str, icon: str, sequence_id: float) -> None:
	if frappe.db.exists("Workspace", title):
		return

	doc = frappe.get_doc(
		{
			"doctype": "Workspace",
			"label": title,
			"title": title,
			"module": DINEXT_MODULE,
			"icon": icon,
			"roles": [{"role": r} for r in SETTINGS_ROLES] if title == SETTINGS_WORKSPACE else [],
			"content": "[]",
			"public": 1,
			"for_user": "",
			"parent_page": "",
			"is_hidden": 0,
			"sequence_id": sequence_id,
		}
	)
	doc.insert(ignore_permissions=True)
