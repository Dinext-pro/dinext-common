"""Install editable defaults for the corporate news workflow."""

import frappe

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


def ensure_defaults():
	meta = frappe.get_meta(news.ARTICLE)
	if meta.custom or not meta.is_submittable:
		return
	for role in (news.AUTHOR, news.CATEGORY_OWNER, news.READER):
		_ensure_record("Role", "role_name", role, desk_access=1)
	ensure_workflow()
	ensure_search_type()


def ensure_workflow():
	if frappe.db.exists("Workflow", {"document_type": news.ARTICLE}):
		return
	for state in (DRAFT, PENDING, REVISION, APPROVED, CANCELLED):
		_ensure_record("Workflow State", "workflow_state_name", state)
	for action in (REQUEST, RETURN, APPROVE):
		_ensure_record("Workflow Action Master", "workflow_action_name", action)
	editor = "doc.owner == frappe.session.user"
	owner = "doc.category_owner == frappe.session.user"
	candidate = {
		"custom_approver_source": "User Field",
		"custom_approver_field": "category_owner",
		"custom_reset_on_change": 1,
	}
	workflow = frappe.get_doc(
		{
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
				_state(PENDING, news.CATEGORY_OWNER),
				_state(REVISION, news.AUTHOR),
				_state(APPROVED, news.CATEGORY_OWNER, 1),
				_state(CANCELLED, news.CATEGORY_OWNER, 2),
			],
			"transitions": [
				_transition(DRAFT, REQUEST, PENDING, news.AUTHOR, editor),
				_transition(REVISION, REQUEST, PENDING, news.AUTHOR, editor),
				_transition(PENDING, APPROVE, APPROVED, news.CATEGORY_OWNER, owner, **candidate),
				_transition(
					PENDING,
					RETURN,
					REVISION,
					news.CATEGORY_OWNER,
					owner,
					custom_comment_is_required=1,
					**candidate,
				),
			],
		}
	)
	workflow.insert(ignore_permissions=True)


def ensure_search_type():
	settings = frappe.get_single("Global Search Settings")
	key = "dinext_corporate_news_search_initialized"
	if frappe.db.get_default(key):
		return
	if not any(row.document_type == news.ARTICLE for row in settings.allowed_in_global_search):
		settings.append("allowed_in_global_search", {"document_type": news.ARTICLE})
		settings.save(ignore_permissions=True)
	frappe.db.set_default(key, 1)
