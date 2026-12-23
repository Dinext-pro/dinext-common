"""Metadata for the checklist fields hosted by a saved document."""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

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
FIELD_NAMES = tuple(field["fieldname"] for field in FIELDS)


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


def _matches_definition(existing, field):
	return existing.fieldtype == field["fieldtype"] and (existing.options or "") == field.get("options", "")


def _repair_layout(doctype):
	custom_fields = {
		row.fieldname: row
		for row in frappe.get_all(
			"Custom Field",
			filters={"dt": doctype, "fieldname": ("in", FIELD_NAMES), "is_system_generated": 1},
			fields=["name", "fieldname", "fieldtype", "options", "insert_after"],
		)
	}
	managed = {
		field["fieldname"]: row
		for field in FIELDS
		if (row := custom_fields.get(field["fieldname"])) and _matches_definition(row, field)
	}
	if TAB not in managed:
		return

	meta = frappe.get_meta(doctype, cached=False)
	current = [field.fieldname for field in meta.fields]
	business_fields = [fieldname for fieldname in current if fieldname not in managed]
	desired = [*business_fields, *managed]
	previous = business_fields[-1] if business_fields else None
	changed = False
	for fieldname, row in managed.items():
		if (row.insert_after or None) != previous:
			# A layout-only repair does not require rebuilding the document's table.
			frappe.db.set_value("Custom Field", row.name, "insert_after", previous)
			changed = True
		previous = fieldname

	if not changed and current == desired:
		return

	if setter := frappe.db.get_value(
		"Property Setter",
		{"doc_type": doctype, "doctype_or_field": "DocType", "property": "field_order"},
		["name", "value"],
		as_dict=True,
	):
		order = frappe.parse_json(setter.value) if setter.value else []
		if (business_order := [fieldname for fieldname in order if fieldname not in managed]) != order:
			frappe.db.set_value("Property Setter", setter.name, "value", frappe.as_json(business_order))

	frappe.clear_cache(doctype=doctype)
	resolved = [field.fieldname for field in frappe.get_meta(doctype, cached=False).fields]
	if resolved != desired:
		# A business field may itself have a checklist field as its insertion anchor.
		# Preserve its effective business order without changing that field's definition.
		if setter:
			frappe.db.set_value("Property Setter", setter.name, "value", frappe.as_json(desired))
			frappe.clear_cache(doctype=doctype)
		else:
			make_property_setter(
				doctype, None, "field_order", frappe.as_json(desired), "Data",
				for_doctype=True, validate_fields_for_doctype=False,
			)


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

		previous = next((df.fieldname for df in reversed(meta.fields) if df.fieldname not in FIELD_NAMES), None)
		entries = []
		for field in FIELDS:
			key = field["fieldname"]
			existing = meta.get_field(key)
			if existing and not _matches_definition(existing, field):
				frappe.throw(_("Checklist field {0} conflicts with existing metadata on {1}.").format(key, doctype))
			if not existing:
				entry = definition(field)
				entry.update(is_system_generated=1, insert_after=previous)
				entries.append(entry)
			previous = key
		work[doctype] = entries
	# Validate every target before issuing schema changes.
	create_custom_fields({doctype: fields for doctype, fields in work.items() if fields}, update=False)
	for doctype in work:
		_repair_layout(doctype)


def install_defaults():
	settings = frappe.get_single(SETTINGS)
	if not settings.enabled_doctypes:
		settings.append("enabled_doctypes", {"reference_doctype": "Task"})
		settings.save(ignore_permissions=True)


def after_migrate():
	if not frappe.db.exists("Role", TEMPLATE_ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": TEMPLATE_ROLE}).insert(ignore_permissions=True)
	settings = frappe.get_single(SETTINGS)
	configure(settings)
	enabled = {row.reference_doctype for row in settings.enabled_doctypes}
	installed = frappe.get_all(
		"Custom Field", filters={"fieldname": TAB, "is_system_generated": 1}, pluck="dt",
	)
	for doctype in sorted(set(installed) - enabled):
		_repair_layout(doctype)
