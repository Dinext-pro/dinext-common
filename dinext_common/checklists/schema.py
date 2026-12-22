"""Metadata for the checklist fields hosted by a saved document."""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

SETTINGS = "Checklist Settings"
TEMPLATE = "Checklist Template"
TEMPLATE_ROLE = "Checklist Template Manager"
EVENT = "Checklist Event"
LIST_TYPE = "Document Checklist"
ITEM_TYPE = "Document Checklist Item"
TAB = "dinext_checklist_tab"
STATUS = "dinext_checklist_status"
EDITOR = "dinext_checklist_editor"
LISTS = "dinext_checklists"
ITEMS = "dinext_checklist_items"
COUNT = "dinext_checklist_count"
DONE = "dinext_checklist_done"
TOTAL = "dinext_checklist_total"

# The order is also the insertion order used to install fields on external DocTypes.
FIELDS = (
	{"fieldname": TAB, "fieldtype": "Tab Break", "label": "Checklists", "hidden": 1},
	{"fieldname": STATUS, "fieldtype": "Data", "label": "Checklist Status"},
	{"fieldname": EDITOR, "fieldtype": "HTML", "label": "Checklists"},
	{"fieldname": LISTS, "fieldtype": "Table", "label": "Document Checklists", "options": LIST_TYPE, "hidden": 1},
	{"fieldname": ITEMS, "fieldtype": "Table", "label": "Checklist Items", "options": ITEM_TYPE, "hidden": 1},
	{"fieldname": COUNT, "fieldtype": "Int", "label": "Checklist Count", "hidden": 1},
	{"fieldname": DONE, "fieldtype": "Int", "label": "Completed Checklist Items", "hidden": 1},
	{"fieldname": TOTAL, "fieldtype": "Int", "label": "Total Checklist Items", "hidden": 1},
)
DERIVED = (STATUS, COUNT, DONE, TOTAL)


def definition(field):
	metadata = dict(field)
	if metadata["fieldtype"] not in {"HTML", "Tab Break"}:
		metadata.update(no_copy=1, allow_on_submit=1)
	if metadata["fieldname"] in DERIVED:
		metadata["read_only"] = 1
	return metadata


def enabled_types():
	return {row.reference_doctype for row in frappe.get_cached_doc(SETTINGS).enabled_doctypes}


def is_host(meta):
	for field in (LISTS, ITEMS):
		expected = LIST_TYPE if field == LISTS else ITEM_TYPE
		df = meta.get_field(field)
		if not df or df.fieldtype != "Table" or df.options != expected:
			return False
	return True


def configure(settings):
	work = {}
	for row in settings.enabled_doctypes:
		doctype = row.reference_doctype
		if doctype in work:
			frappe.throw(_("Document type {0} is listed more than once.").format(doctype))
		meta = frappe.get_meta(doctype)
		excluded = frappe.get_hooks("checklist_excluded_doctypes", [])
		if meta.istable or meta.issingle or meta.is_virtual or doctype in excluded:
			frappe.throw(_("Checklists are unavailable for document type {0}.").format(doctype))

		checklist_fields = {field["fieldname"] for field in FIELDS}
		previous = next((df.fieldname for df in reversed(meta.fields) if df.fieldname not in checklist_fields), None)
		entries = []
		for field in FIELDS:
			key = field["fieldname"]
			existing = meta.get_field(key)
			if existing and (
				existing.fieldtype != field["fieldtype"] or (existing.options or "") != (field.get("options") or "")
			):
				frappe.throw(_("Checklist field {0} conflicts with existing metadata on {1}.").format(key, doctype))
			if not existing:
				entry = definition(field)
				entry.update(is_system_generated=1, insert_after=previous)
				entries.append(entry)
			previous = key
		work[doctype] = entries
	# Validate every target before issuing schema changes.
	create_custom_fields({doctype: fields for doctype, fields in work.items() if fields}, update=False)


def after_migrate():
	if not frappe.db.exists("Role", TEMPLATE_ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": TEMPLATE_ROLE}).insert(ignore_permissions=True)
	configure(frappe.get_single(SETTINGS))
