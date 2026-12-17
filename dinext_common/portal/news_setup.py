"""Install editable defaults for the corporate news workflow."""

import frappe
from frappe import _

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
	ensure_kinds()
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


def ensure_kinds():
	key = "dinext_publication_kinds_initialized"
	if not frappe.db.exists("DocType", "Publication Kind") or frappe.db.get_default(key):
		return
	if not frappe.db.count("Publication Kind"):
		from frappe.translate import get_all_translations, get_translations_from_apps

		lang = frappe.db.get_single_value("System Settings", "language") or "en"
		# During migration the merged catalog can still predate this app's new contextual translations.
		labels = get_translations_from_apps(lang, ["dinext_common"]) | get_all_translations(lang)
		for kind in ("News", "Article"):
			_ensure_record("Publication Kind", "kind_name", labels.get(f"{kind}:Publication Kind", kind))
	frappe.db.set_default(key, 1)


def ensure_workflow():
	if frappe.db.exists("Workflow", {"name": WORKFLOW, "document_type": news.ARTICLE}):
		_update_author_routing(frappe.get_doc("Workflow", WORKFLOW))
		return
	if frappe.db.exists("Workflow", {"document_type": news.ARTICLE}):
		return
	for state in (DRAFT, PENDING, REVISION, APPROVED, CANCELLED):
		_ensure_record("Workflow State", "workflow_state_name", state)
	for action in (REQUEST, RETURN, APPROVE):
		_ensure_record("Workflow Action Master", "workflow_action_name", action)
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
				_request_transition(DRAFT),
				_request_transition(REVISION),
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
