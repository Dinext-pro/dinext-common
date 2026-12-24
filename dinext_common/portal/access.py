"""Permission-checked records for configurable portal features."""

import frappe
from frappe import _
from frappe.model import get_permitted_fields
from frappe.utils import strip_html

TEXT_FIELDS = {"Data", "Small Text", "Text", "Long Text", "Text Editor", "Select", "Link", "Read Only"}
FILTER_FIELDS = {"Data", "Select", "Link", "Check", "Int"}
DATE_FIELDS = {"Date", "Datetime"}


def selection(value):
	"""Validate saved or requested document names without translating them."""
	if value is None:
		return []
	if not isinstance(value, list) or any(
		not isinstance(name, str) or not name or len(name) > 140 or "<" in name or ">" in name
		for name in value
	):
		return None
	return list(dict.fromkeys(value))


def validate_source(doctype):
	meta = frappe.get_meta(doctype)
	if meta.issingle or meta.istable or meta.get('is_virtual'):
		frappe.throw(_("Select a document type with a standard Desk form."))
	return meta


def validate_field(meta, field, types, *, required=False):
	if not field and not required:
		return
	df = meta.get_field(field)
	if not df or df.fieldtype not in types or df.get('is_virtual'):
		frappe.throw(_("Invalid field {0} on {1}.").format(field, meta.name))


def text(value):
	return " ".join(strip_html(str(value or "")).split())


def eligible_record(doctype, name, filters=None):
	if not frappe.has_permission(doctype, "read"):
		return None
	filters = {"name": name, "docstatus": ["<", 2], **(filters or {})}
	try:
		if not frappe.get_list(doctype, filters=filters, pluck="name", limit=1):
			return None
		doc = frappe.get_doc(doctype, name)
		return doc if doc.has_permission("read") else None
	except (frappe.DoesNotExistError, frappe.PermissionError):
		return None


def readable_fields(doctype):
	return set(get_permitted_fields(doctype, permission_type="read", ignore_virtual=True))


def form_route(doctype, name):
	from urllib.parse import quote

	from frappe.desk.utils import slug

	return f"/app/{slug(doctype)}/{quote(name, safe='')}"
