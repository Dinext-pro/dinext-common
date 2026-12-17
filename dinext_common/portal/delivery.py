"""Queue one publication, then atomically record the bell and receipt for each reader."""

from datetime import timedelta
from hashlib import sha256

import frappe
from frappe.desk.doctype.notification_settings.notification_settings import is_notifications_enabled
from frappe.email.doctype.notification.notification import get_context
from frappe.utils import cstr, get_datetime, now_datetime

from dinext_common.portal import announcements as rules
from dinext_common.portal import news
from dinext_common.portal.access import eligible_record, readable_fields
from dinext_common.workflow_approval.email_access import recipient_user, visible_document

QUEUE = "Desk Announcement Delivery"


def _key(*parts):
	return sha256("\0".join(map(str, parts)).encode()).hexdigest()


def _start(config, doc):
	value = doc.get(config.starts_field) if config.starts_field else None
	return get_datetime(value) if value else None


def _eligible(config, doc, now):
	if not doc or doc.docstatus == 2 or cstr(doc.get(config.urgency_field)) != config.urgency_value:
		return False
	if doc.doctype == news.ARTICLE and doc.docstatus != 1:
		return False
	if config.state_field and cstr(doc.get(config.state_field)) != config.state_value:
		return False
	if config.starts_field and not _start(config, doc):
		return False
	end = rules.expiry(config, doc)
	return not end or end > max(now, _start(config, doc) or now)


def _record(key, config, doc, due, recipient=None):
	# This is an internal ledger without publication text. Readers cannot edit it.
	frappe.get_doc(
		{
			"doctype": QUEUE,
			"document_type": doc.doctype,
			"document_name": doc.name,
			"notification": config.notification,
			"recipient": recipient,
			"due_at": due,
			"status": "Delivered" if recipient else "Pending",
		}
	).insert(ignore_permissions=True, set_name=key)


def schedule(config, doc, method, args=()):
	now = now_datetime()
	if method == "after_rename" and args:
		frappe.db.set_value(
			QUEUE, {"document_type": doc.doctype, "document_name": args[0]}, "document_name", doc.name
		)
	# Creation time survives renames. Include the original name to distinguish bulk inserts.
	filters = {
		"document_type": doc.doctype,
		"document_name": doc.name,
		"notification": config.notification,
		"recipient": ["is", "not set"],
	}
	row = frappe.db.get_value(QUEUE, filters, ["name", "status"], as_dict=True, for_update=True)
	if row and row.status == "Delivered":
		return
	if method in ("after_delete", "on_cancel") or not _eligible(config, doc, now):
		if row:
			frappe.db.set_value(QUEUE, row.name, "status", "Cancelled")
		return
	due = _start(config, doc) or now
	if not row:
		before = doc.get_doc_before_save()
		if before and _eligible(config, before, now) and (_start(config, before) or now) <= now:
			# Do not send the historical archive on the first unrelated edit.
			return
		key = _key(doc.doctype, doc.name, doc.creation, config.notification)
		_record(key, config, doc, due)
	else:
		key = row.name
		frappe.db.set_value(QUEUE, key, {"status": "Pending", "due_at": due, "attempts": 0})
	if due <= now:
		frappe.enqueue(
			"dinext_common.portal.delivery.deliver", key=key, queue="short", enqueue_after_commit=True
		)


def _recipients(rule, doc):
	context = get_context(doc)
	if rule.condition and not frappe.safe_eval(rule.condition, None, context):
		return []
	addresses = {
		email.strip() for group in rule.get_list_of_recipients(doc, context) for email in group if email
	}
	if not addresses:
		return []
	# Trusted recipient enumeration only. Check the actual source as the recipient before delivery.
	return frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "email": ["in", sorted(addresses)]},
		pluck="name",
	)


def _notify(key, config, doc, rule, user):
	receipt = _key(key, user)
	if frappe.db.exists(QUEUE, receipt) or not is_notifications_enabled(user):
		return
	with recipient_user(user):
		if not rules.audience_allowed(config, doc, user) or config.headline_field not in readable_fields(
			doc.doctype
		):
			return
		if not eligible_record(doc.doctype, doc.name):
			return
		context = get_context(visible_document(doc, user))
		title = frappe.render_template(
			rule.notification_title or rule.subject or "{{ doc.get_title() }}", context
		)
		message = frappe.render_template(rule.notification_message or "", context)
	if not _eligible(config, doc, now_datetime()):
		return
	# The queue row is locked. Both inserts commit together, including on worker retry.
	_record(receipt, config, doc, now_datetime(), user)
	frappe.get_doc(
		{
			"doctype": "Notification Log",
			"type": "Alert",
			"for_user": user,
			"document_type": doc.doctype,
			"document_name": doc.name,
			"from_user": doc.modified_by or doc.owner,
			"title": title,
			"subject": title,
			"description": message,
		}
	).insert(ignore_permissions=True)


def _process(key):
	item = frappe.db.get_value(QUEUE, key, ["document_type", "document_name", "notification"], as_dict=True)
	if not item:
		return
	config = rules.settings()
	# Lock in the same source -> queue order used on save.
	doc = None
	if (
		config
		and config.enabled
		and config.document_type == item.document_type
		and config.notification == item.notification
	):
		try:
			doc = frappe.get_doc(item.document_type, item.document_name, for_update=True)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
	row = frappe.db.get_value(
		QUEUE, key, ["status", "due_at", "recipient", "document_name"], as_dict=True, for_update=True
	)
	now = now_datetime()
	if (
		not row
		or row.recipient
		or row.status not in ("Pending", "Failed")
		or row.document_name != item.document_name
		or row.due_at > now
	):
		return
	if not doc or not _eligible(config, doc, now) or not frappe.db.exists("Notification", item.notification):
		frappe.db.set_value(QUEUE, key, "status", "Cancelled")
		return
	start = _start(config, doc)
	if start and start > now:
		frappe.db.set_value(QUEUE, key, "due_at", start)
		return
	rule = frappe.get_doc("Notification", item.notification)
	if not rule.enabled or not rules.valid_rule(rule, config):
		frappe.db.set_value(QUEUE, key, "status", "Cancelled")
		return
	for user in _recipients(rule, doc):
		_notify(key, config, doc, rule, user)
	frappe.db.set_value(QUEUE, key, "status", "Delivered")
	rules.invalidate()


def deliver(key):
	"""Worker entry point. A failure rolls back both receipts and logs."""
	try:
		_process(key)
	except Exception as error:
		frappe.db.rollback()
		row = frappe.db.get_value(QUEUE, key, ["attempts", "status", "due_at"], as_dict=True, for_update=True)
		if row and row.status in ("Pending", "Failed") and row.due_at <= now_datetime():
			delay = min(60, 2 ** min(row.attempts or 0, 6))
			frappe.db.set_value(
				QUEUE,
				key,
				{
					"status": "Failed",
					"attempts": (row.attempts or 0) + 1,
					"due_at": now_datetime() + timedelta(minutes=delay),
				},
			)
		frappe.logger("dinext_announcements").error("Delivery %s failed (%s)", key, type(error).__name__)


def dispatch_due():
	"""Only the scheduler reads across the private queue. Each publication commits independently."""
	for name in frappe.get_all(
		QUEUE,
		filters={"status": ["in", ["Pending", "Failed"]], "due_at": ["<=", now_datetime()]},
		order_by="due_at asc",
		limit=100,
		pluck="name",
	):
		deliver(name)
		frappe.db.commit()
