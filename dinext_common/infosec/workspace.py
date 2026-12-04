"""Information Security navigation and native journal reports."""

import json
from html import escape
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils.data import get_absolute_url, get_datetime

from dinext_common.infosec.deletion import SNAPSHOT
from dinext_common.infosec.management import can_read_journal, read_audit_events
from dinext_common.infosec.privacy_metrics import REPORT as METRICS_REPORT
from dinext_common.infosec.settings import (
	ACTION_ROLES,
	ROLES,
	SETTINGS,
	can,
	current_roles,
	ensure_roles,
)
from dinext_common.setup.hub_catalog import (
	ensure_workspace_settings,
	register_hub_items,
	register_hub_sections,
)

WORKSPACE = "Information Security"
WORKSPACE_ICON = "es-line-lock"
HUB_BLOCK = "Information Security Hub"
HUB_WIDGET = "information-security-hub"
LAYOUT_ROLES = ("System Manager", "Workspace Manager")
WORKSPACE_ROLES = (*ROLES, *LAYOUT_ROLES)
REPORTS = {
	"application": "Application Audit Journal",
	"administrative": "Administrative Audit Journal",
}
REPORT_STREAMS = {name: stream for stream, name in REPORTS.items()} | {METRICS_REPORT: "application"}
EVENT_DOCTYPES = {
	"Application Audit Event": "application",
	"Administrative Audit Event": "administrative",
}
OPERATION_PAGES = {
	"audit-export": "export",
	"audit-rotation": "rotation",
	"audit-snapshots": "snapshot",
}
LAYOUT_URL = "/app/dinext-workspace-settings/Information%20Security"

SECTIONS = ("Audit Journals", "Accounts and Permissions", "Security Policies", "Storage and Delivery")
CARDS = (
	("Audit Journals", "Report", REPORTS["application"], REPORTS["application"],
		"Review sign-in attempts, access denials and file downloads. Find related events by session or request.",
		"file", "application"),
	("Audit Journals", "Report", REPORTS["administrative"], REPORTS["administrative"],
		"Review changes to accounts, roles, permissions and security settings. "
		"See who made each change and which fields changed.", "file", "administrative"),
	("Audit Journals", "Report", METRICS_REPORT, METRICS_REPORT,
		"Review totals for sign-ins and personal data disclosures. Download the summary in Excel with export access.",
		"file", "application"),
	("Audit Journals", "Page", "audit-snapshots", "Deletion Snapshots",
		"Open a saved copy of a deleted document and its version history. Find the snapshot ID in the deletion event.",
		"file", "snapshot"),
	("Accounts and Permissions", "DocType", "User", "Users",
		"Check whether an account is active and which roles or role profile are assigned. Enable or disable accounts.",
		"users", None),
	("Accounts and Permissions", "DocType", "Role", "Roles",
		"Create and manage roles. Check which roles are active and which grant access to Desk.", "share", None),
	("Accounts and Permissions", "DocType", "Role Profile", "Role Profiles",
		"Group roles into a profile so you can assign the same set of roles to multiple users.", "users", None),
	("Accounts and Permissions", "DocType", "User Permission", "User Permissions",
		"Restrict a user's access to records by linked values such as company or project.", WORKSPACE_ICON, None),
	("Accounts and Permissions", "Page", "permission-manager", "Role Permissions Manager",
		"Set what each role can do for a document type, including reading, creating, editing and deleting records.",
		WORKSPACE_ICON, None),
	("Accounts and Permissions", "DocType", "Permission Inspector", "Permission Inspector",
		"Check a user's permission for a document type or a specific record. "
		"See how the system made its access decision.", "search", None),
	("Accounts and Permissions", "Report", "Permitted Documents For User", "Permitted Documents For User",
		"List the records of a selected document type that a user can access. Show their permissions for each record.",
		"file", None),
	("Security Policies", "DocType", SETTINGS, SETTINGS,
		"Choose what to audit, which sources can send events and how long to keep records. "
		"Configure journal integrity checks.", "setting", "policy"),
	("Security Policies", "DocType", "Personal Data Source", "Personal Data Sources",
		"Select the records and fields a person can receive in a JSON download.", WORKSPACE_ICON, "policy"),
	("Security Policies", "DocType", "Privacy Resource", "Privacy Resources",
		"Choose the Website, Desk and API operations covered by consent and personal data audit.",
		WORKSPACE_ICON, "policy"),
	("Security Policies", "DocType", "Privacy Consent Policy", "Privacy Consent Policies",
		"Manage consent policies for selected audiences and resources.", WORKSPACE_ICON, "policy"),
	("Security Policies", "DocType", "Privacy Consent Version", "Privacy Consent Versions",
		"Publish consent terms and require users to accept the current version.", WORKSPACE_ICON, "policy"),
	("Security Policies", "DocType", "System Settings", "System Settings",
		"Manage site-wide sign-in options, session timeouts, password rules and two-factor authentication.",
		"setting", None),
	("Security Policies", "URL", LAYOUT_URL, "Workspace Layout",
		"Arrange cards into sections, set their order and choose which to show. Add links to forms, pages and reports.",
		"setting", None),
	("Storage and Delivery", "Page", "audit-export", "Audit Export",
		"Filter events in an available journal by date, actor or event type. Download the results as JSON.",
		"es-line-download", "export"),
	("Storage and Delivery", "Page", "audit-rotation", "Audit Rotation",
		"Check the current journal generation, request archival and track whether the archive was confirmed.",
		"es-line-archive", "rotation"),
)
CARD_ACTIONS = {(element, target): action for _, element, target, _, _, _, action in CARDS if action}

JOURNAL_COLUMNS = (
	("has_investigation_context", "Investigation Context", "Data", 170),
	("occurred_at", "Occurred At (UTC)", "Data", 180),
	("kind", "Event Type", "Data", 190),
	("outcome", "Outcome", "Data", 100),
	("actor", "Actor", "Data", 190),
	("target_type", "Target Type", "Data", 150),
	("target_name", "Target Name", "Data", 190),
	("session_id", "Session ID", "Data", 210),
	("request_id", "Request ID", "Data", 210),
	("event_id", "Event ID", "Data", 220),
	("source", "Source", "Data", 150),
	("generation", "Generation", "Data", 160),
	("details", "Details", "Data", 300),
)


def ensure_workspace():
	"""Install defaults once while preserving the site's layout and local cards."""
	ensure_roles()
	_ensure_hub_block()
	_ensure_workspace_document()
	if not frappe.db.exists("Dinext Workspace Settings", WORKSPACE):
		catalog = ensure_workspace_settings(WORKSPACE, roles=WORKSPACE_ROLES)
		if not catalog or catalog.meta.issingle:
			return
		catalog.show_frequent_pages = 0
		catalog.show_recent_pages = 0
		catalog.save(ignore_permissions=True)

	register_hub_sections(
		[{"section": section, "card_columns": 3} for section in SECTIONS],
		source_app="dinext_common",
		settings_name=WORKSPACE,
	)
	register_hub_items(
		[
			{
				"section": section,
				"element_type": element,
				"target": target,
				"label": label,
				"description": description,
				"icon": icon,
				"required_role": ACTION_ROLES.get(action),
			}
			for section, element, target, label, description, icon, action in CARDS
		],
		source_app="dinext_common",
		settings_name=WORKSPACE,
		backfill_icons=False,
	)


def _ensure_hub_block():
	values = {
		"html": '<div class="dinext-workspace-hub" data-settings-name="Information Security"></div>',
		"script": (
			'frappe.require("/assets/dinext_common/js/workspace_hub.js", () => '
			'dinext_common.workspace_hub.mount(root_element, "Information Security"));'
		),
	}
	if not frappe.db.exists("Custom HTML Block", HUB_BLOCK):
		frappe.get_doc({"doctype": "Custom HTML Block", "name": HUB_BLOCK, **values}).insert(
			ignore_permissions=True,
		)
		return

	block = frappe.get_doc("Custom HTML Block", HUB_BLOCK)
	if any(block.get(field) != value for field, value in values.items()):
		block.update(values)
		block.save(ignore_permissions=True)


def _ensure_workspace_document():
	if frappe.db.exists("Workspace", WORKSPACE):
		return

	roles = [{"role": role} for role in WORKSPACE_ROLES]
	widget = {"id": HUB_WIDGET, "type": "custom_block", "data": {"custom_block_name": HUB_BLOCK, "col": 12}}
	workspace = frappe.get_doc({
		"doctype": "Workspace", "label": WORKSPACE, "title": WORKSPACE, "module": "Dinext Common",
		"content": json.dumps([widget]), "icon": WORKSPACE_ICON, "indicator_color": "blue", "sequence_id": 5,
		"public": 1, "is_hidden": 0, "roles": roles,
		"custom_blocks": [{"custom_block_name": HUB_BLOCK, "label": HUB_BLOCK}],
	})
	workspace.insert(ignore_permissions=True)


def can_edit_layout():
	if frappe.session.user == "Administrator":
		return True
	return bool(set(LAYOUT_ROLES).intersection(current_roles()))


def can_open_workspace():
	return can("workspace") or can_edit_layout()


def _allowed_export_streams():
	return [stream for stream in REPORTS if can_read_journal(stream)]


@frappe.whitelist()
def get_export_streams():
	from dinext_common.infosec.management import authorize

	authorize("export")
	return _allowed_export_streams()


def can_view_hub_item(element_type, target):
	"""Check the operation grant and the destination's own Desk permissions."""
	action = CARD_ACTIONS.get((element_type, target))
	if action and not can(action):
		return False
	if action == "export" and not _allowed_export_streams():
		return False

	if element_type == "Report":
		return _can_run_report(target)
	if element_type == "DocType":
		return bool(frappe.db.exists("DocType", target) and frappe.has_permission(target, "read"))
	if element_type == "Page":
		return bool(frappe.db.exists("Page", target) and frappe.get_doc("Page", target).is_permitted())
	if element_type == "Workspace":
		from frappe.desk.desktop import Workspace as DeskWorkspace

		if target == WORKSPACE and not can_open_workspace():
			return False
		try:
			workspace = DeskWorkspace({"name": target}, minimal=True)
			return bool(workspace.doc.public and not workspace.doc.is_hidden and workspace.is_permitted())
		except (frappe.PermissionError, frappe.DoesNotExistError):
			return False
	if element_type == "URL" and target == LAYOUT_URL:
		return can_edit_layout() and frappe.has_permission("Dinext Workspace Settings", "write", WORKSPACE)
	return True


def hub_item_route(element_type, target):
	from dinext_common.workspace_hub import _desk_route, _get_route

	if not can_view_hub_item(element_type, target):
		return None
	if element_type == "Report":
		report = frappe.get_cached_doc("Report", target)
		if report.report_type == "Report Builder":
			return f"{_desk_route(report.ref_doctype)}/view/report/{quote(target, safe='')}"
		return _desk_route(target, "query-report")
	if element_type in {"DocType", "Page"}:
		return _desk_route(target)
	return _get_route(element_type, target)


def _can_run_report(name):
	if stream := REPORT_STREAMS.get(name):
		return can_read_journal(stream)
	seen = set()
	while name and name not in seen and frappe.db.exists("Report", name):
		seen.add(name)
		report = frappe.get_doc("Report", name)
		if report.disabled or report.name in REPORT_STREAMS or report.ref_doctype in EVENT_DOCTYPES or not report.is_permitted():
			return False
		if not report.has_permission("read"):
			return False
		if report.report_type != "Custom Report":
			return frappe.has_permission(report.ref_doctype, "report")
		name = report.reference_report
	return False


@frappe.whitelist()
def get_desktop_page(page: str):
	"""Apply Workspace roles to the direct Desk page endpoint as well as the sidebar."""
	from frappe.desk.desktop import get_desktop_page as original

	check_desktop_page_access(page)
	return original(page)


def check_desktop_page_access(page):
	parsed = frappe.parse_json(page)
	name = parsed.get("name") if isinstance(parsed, dict) else None
	if name and (name == WORKSPACE or frappe.db.exists("Workspace", name) == WORKSPACE) and not can_open_workspace():
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist(allow_guest=True)
def get_operations_page(name: str):
	from frappe.desk.desk_page import getpage as original

	action = OPERATION_PAGES.get(frappe.db.exists("Page", name))
	if action and (not can(action) or (action == "export" and not _allowed_export_streams())):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return original(name)


@frappe.whitelist()
def get_doctype_meta(doctype: str, with_parent: int | bool = False, cached_timestamp: str | None = None):
	from frappe.desk.form.load import getdoctype as original

	if doctype not in {"Dinext Workspace Settings", SETTINGS}:
		overrides = frappe.get_hooks("override_whitelisted_methods", {}).get("frappe.desk.form.load.getdoctype", [])
		own = f"{__name__}.get_doctype_meta"
		if len(overrides) > 1 and overrides[-1] == own and not frappe.flags.get("audit_form_metadata_delegating"):
			frappe.flags.audit_form_metadata_delegating = True
			try:
				return frappe.get_attr(overrides[-2])(
					doctype=doctype, with_parent=with_parent, cached_timestamp=cached_timestamp,
				)
			finally:
				frappe.flags.pop("audit_form_metadata_delegating", None)
		return original(doctype, with_parent, cached_timestamp)

	# Frappe reports a permission message while probing optional Kanban columns.
	# A journal reader has no Kanban grant, and neither of these forms needs a board.
	log = frappe.local.message_log
	start = len(log)
	result = original(doctype, with_parent, cached_timestamp)
	board = _("Kanban Board")
	optional_messages = {
		_("No permission to read {0}").format(board),
		_("User {0} does not have doctype access via role permission for document {1}").format(
			frappe.bold(frappe.session.user), frappe.bold(board),
		),
	}
	log[start:] = [item for item in log[start:] if item.get("message") not in optional_messages]
	return result


def execute_journal(stream, filters=None):
	filters = dict(frappe.parse_json(filters) or {})
	cursor = filters.pop("cursor", None)
	filters.pop("translate_data", None)
	frappe.local.audit_report_read_invoked = True
	result = read_audit_events(stream, filters, cursor)
	columns = [
		{"fieldname": field, "label": _(label), "fieldtype": fieldtype, "width": width}
		for field, label, fieldtype, width in JOURNAL_COLUMNS
	]
	show_snapshots = can("snapshot")
	rows = [_journal_row(row, show_snapshots) for row in result["rows"]]
	if any(row.get("snapshot_id") for row in rows):
		columns.append({"fieldname": "snapshot_id", "label": _("Snapshot ID"), "fieldtype": "Data", "width": 190})
	status = _journal_pagination(REPORTS[stream], filters, cursor, result["next_cursor"])
	if result.get("skipped_invalid"):
		warning = escape(_("The audit journal skipped invalid records on this page."))
		status = " ".join(part for part in (warning, status) if part)
	return columns, rows, status


def _journal_row(event, show_snapshots):
	row = {field: event[field] for field, *_ in JOURNAL_COLUMNS if field in event}
	if event.get("context"):
		row["has_investigation_context"] = True
	doctype, name = event.get("target_type"), event.get("target_name")
	details = row.get("details")
	if not isinstance(details, dict):
		return row
	row["details"] = json.dumps(details, ensure_ascii=False, separators=(",", ":"))

	kind = event.get("kind")
	if kind == "object.delete" and show_snapshots and (snapshot_id := details.get("snapshot_id")):
		if frappe.db.exists(SNAPSHOT, {"name": snapshot_id, "target_type": doctype, "target_name": name}):
			row["snapshot_id"] = snapshot_id
	if (
		kind == "object.access" and event.get("outcome") == "success" and event.get("source") in {"desk", "rest"}
		and details.get("operation") != "delete" and (created_at := details.get("document_created_at"))
		and doctype and name and frappe.db.exists("DocType", doctype) and frappe.has_permission(doctype, "read")
	):
		try:
			doc = frappe.get_doc(doctype, name)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
		else:
			try:
				observed_creation = get_datetime(created_at)
			except (OverflowError, ValueError):
				return row
			if doc.creation and get_datetime(doc.creation) == observed_creation and doc.has_permission("read"):
				row["target_route"] = get_absolute_url(doctype, name)
	return row


def _journal_pagination(report, filters, cursor, next_cursor):
	if not cursor and not next_cursor:
		return None

	base = "/app/query-report/" + quote(report, safe="")

	def link(label, query):
		url = base + ("?" + urlencode(query) if query else "")
		return f'<a class="btn btn-default btn-xs" data-audit-journal-filter href="{escape(url)}">{escape(label)}</a>'

	links = []
	if cursor:
		links.append(link(_("First Page"), filters))
	if next_cursor:
		links.append(link(_("Next Page"), {**filters, "cursor": next_cursor}))
	return " ".join(links)
