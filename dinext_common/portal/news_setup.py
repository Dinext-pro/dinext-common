"""Install editable defaults for the corporate news workflow."""

import frappe
from frappe import _
from frappe.permissions import SYSTEM_USER_ROLE

from dinext_common.portal import news

DRAFT = "Draft"
PENDING = "Pending News Approval"
REVISION = "News Revision Requested"
APPROVED = "News Approved"
CANCELLED = "Cancelled"
REQUEST = "Request News Approval"
RETURN = "Return News for Revision"
APPROVE = "Approve News"
WORKFLOW = "Corporate News Approval"
STATE_FIELD = "workflow_state"
AUTHOR_CONDITION = "doc.owner == frappe.session.user"
AUTHOR_SOURCE = {
	"custom_approver_source": "Registered Source",
	"custom_approver_provider": news.AUTHOR,
}


def _ensure_record(doctype, field, value, **extra):
	if not frappe.db.exists(doctype, value):
		frappe.get_doc({"doctype": doctype, field: value, **extra}).insert(ignore_permissions=True)


def _state(state, role, docstatus=0):
	return {"state": state, "allow_edit": role, "doc_status": str(docstatus)}


def _transition(state, action, next_state, role, condition, **extra):
	return {
		"state": state,
		"action": action,
		"next_state": next_state,
		"allowed": role,
		"condition": condition,
		"allow_self_approval": 1,
		"custom_parallel_approval_policy": "Any",
		**extra,
	}


def _request_transition(state):
	return _transition(state, REQUEST, PENDING, "Desk User", AUTHOR_CONDITION, **AUTHOR_SOURCE)


def _update_author_routing(workflow):
	changed = False
	for row in workflow.transitions:
		if (
			row.state in {DRAFT, REVISION}
			and row.action == REQUEST
			and row.next_state == PENDING
			and row.allowed == news.AUTHOR
			and row.condition == AUTHOR_CONDITION
			and (row.custom_approver_source or "Role") == "Role"
		):
			row.update({"allowed": "Desk User", **AUTHOR_SOURCE})
			changed = True
	if changed:
		workflow.save(ignore_permissions=True)


def ensure_defaults():
	meta = frappe.get_meta(news.ARTICLE)
	if meta.custom or not meta.is_submittable:
		return
	for role in (news.AUTHOR, news.CATEGORY_OWNER, news.READER):
		_ensure_record("Role", "role_name", role, desk_access=1)
	ensure_workflow()
	ensure_publication_settings()
	ensure_search_type()
	from dinext_common.portal.editorial import provision

	provision()


def ensure_publication_settings():
	"""Frappe initializes singles before the workflow is installed. Seed valid links just once."""
	key = "dinext_publication_settings_initialized"
	if frappe.db.get_default(key) or not frappe.db.exists("DocType", "Publication Settings"):
		return
	settings = frappe.get_single("Publication Settings")
	mapping = {"draft_state": DRAFT, "review_state": PENDING, "revision_state": REVISION}
	if not any(settings.get(field) for field in mapping) and frappe.db.exists(
		"Workflow", {"name": WORKFLOW, "document_type": news.ARTICLE, "is_active": 1}
	):
		states = {row.state for row in frappe.get_doc("Workflow", WORKFLOW).states}
		if set(mapping.values()) <= states:
			settings.update(mapping)
			settings.save(ignore_permissions=True)
	frappe.db.set_default(key, 1)


def _workflow_defaults(owner_role):
	owner = "doc.category_owner == frappe.session.user"
	candidate = {
		"custom_approver_source": "User Field",
		"custom_approver_field": "category_owner",
		"custom_reset_on_change": 1,
	}
	return {
		"doctype": "Workflow",
		"workflow_name": WORKFLOW,
		"document_type": news.ARTICLE,
		"workflow_state_field": STATE_FIELD,
		"is_active": 1,
		"send_email_alert": 0,
		"custom_selection_order": 10,
		"custom_activation_condition": "doc.docstatus == 0",
		"custom_recheck_approver_eligibility": 1,
		"states": [
			_state(DRAFT, news.AUTHOR),
			_state(PENDING, owner_role),
			_state(REVISION, news.AUTHOR),
			_state(APPROVED, owner_role, 1),
			_state(CANCELLED, owner_role, 2),
		],
		"transitions": [
			_request_transition(DRAFT),
			_request_transition(REVISION),
			_transition(PENDING, APPROVE, APPROVED, owner_role, owner, **candidate),
			_transition(
				PENDING,
				RETURN,
				REVISION,
				owner_role,
				owner,
				custom_comment_is_required=1,
				**candidate,
			),
		],
	}


def _update_stock_owner_routing(workflow):
	"""Keep customer workflow rules, including routes based on another role."""
	legacy = _workflow_defaults(news.CATEGORY_OWNER)
	if any(
		str(workflow.get(k) or "") != str(v or "")
		for k, v in legacy.items()
		if k not in {"states", "transitions"}
	):
		return
	for table in ("states", "transitions"):
		rows = workflow.get(table)
		expected = legacy[table]
		if len(rows) != len(expected) or any(
			any(str(row.get(k) or "") != str(v or "") for k, v in stock.items())
			for row, stock in zip(rows, expected, strict=True)
		):
			return
		if table == "states" and any(row.update_field for row in rows):
			return
	for row in workflow.states:
		if row.allow_edit == news.CATEGORY_OWNER:
			row.allow_edit = SYSTEM_USER_ROLE
	for row in workflow.transitions:
		if row.allowed == news.CATEGORY_OWNER:
			row.allowed = SYSTEM_USER_ROLE
	workflow.save(ignore_permissions=True)


def ensure_workflow():
	if frappe.db.exists("Workflow", {"name": WORKFLOW, "document_type": news.ARTICLE}):
		workflow = frappe.get_doc("Workflow", WORKFLOW)
		_update_author_routing(workflow)
		_update_stock_owner_routing(workflow)
		return
	if frappe.db.exists("Workflow", {"document_type": news.ARTICLE}):
		return
	for state in (DRAFT, PENDING, REVISION, APPROVED, CANCELLED):
		_ensure_record("Workflow State", "workflow_state_name", state)
	for action in (REQUEST, RETURN, APPROVE):
		_ensure_record("Workflow Action Master", "workflow_action_name", action)
	frappe.get_doc(_workflow_defaults(SYSTEM_USER_ROLE)).insert(ignore_permissions=True)


def ensure_search_type():
	settings = frappe.get_single("Global Search Settings")
	key = "dinext_corporate_news_search_initialized"
	if frappe.db.get_default(key):
		return
	if not any(row.document_type == news.ARTICLE for row in settings.allowed_in_global_search):
		settings.append("allowed_in_global_search", {"document_type": news.ARTICLE})
		settings.save(ignore_permissions=True)
	frappe.db.set_default(key, 1)
