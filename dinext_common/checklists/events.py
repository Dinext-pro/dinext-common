"""Record transitions in the parent document's transaction."""

import frappe

from .schema import EVENT

_EVENT_FIELDS = (
	"checklist_key", "checklist_title", "item_name", "item_subject", "completed", "actor", "occurred_at",
)


def record(doc, method=None):
	events = doc.flags.pop("checklist_events", [])
	if not events:
		return
	# All events come from the validated parent transition. Insert them in
	# batches in the same transaction, without invoking unrelated form hooks.
	fields = [
		"name", "docstatus", "reference_doctype", "reference_name", "owner", "modified_by", "creation", "modified",
		*_EVENT_FIELDS,
	]
	frappe.db.bulk_insert(EVENT, fields, (
		(
			frappe.generate_hash(length=20), 0, doc.doctype, doc.name,
			event["actor"], event["actor"], event["occurred_at"], event["occurred_at"],
			*(event[key] for key in _EVENT_FIELDS),
		)
		for event in events
	))


def rename(doc, method, old_name, new_name, merge=False):
	if not doc.meta.has_field("dinext_checklists"):
		return
	frappe.db.set_value(
		EVENT,
		{"reference_doctype": doc.doctype, "reference_name": old_name},
		"reference_name",
		new_name,
		update_modified=False,
	)


def delete(doc, method=None):
	if doc.meta.has_field("dinext_checklists"):
		frappe.db.delete(EVENT, {"reference_doctype": doc.doctype, "reference_name": doc.name})
