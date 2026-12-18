"""Installation data and display labels for the publication catalogs."""

import frappe
from frappe import _
from frappe.desk.search import get_link_title as native_link_title
from frappe.utils import cint

from dinext_common.portal.news import CATEGORY

KIND = "Publication Kind"
TITLE_FIELDS = {CATEGORY: "category_title", KIND: "kind_name"}


def install():
	"""Fill each empty catalog once, during the first installation of Common."""
	starter = frappe.get_file_json(frappe.get_app_path("dinext_common", "portal", "publication_catalog.json"))
	for doctype, title_field in TITLE_FIELDS.items():
		if not frappe.db.count(doctype):
			for title in starter[doctype]:
				frappe.get_doc(
					{"doctype": doctype, title_field: title, "disabled": int(doctype == CATEGORY)}
				).insert(ignore_permissions=True)


def translate_title(doctype, title):
	return _(title, context=KIND if doctype == KIND else None) if title else title


@frappe.whitelist()
def get_link_title(doctype: str, docname: str | int):
	if doctype != KIND:
		return native_link_title(doctype, docname)
	doc = frappe.get_doc(doctype, docname) if frappe.db.exists(doctype, docname) else None
	if doc and (doc.has_permission("read") or doc.has_permission("select")):
		return translate_title(KIND, doc.kind_name)
	return docname


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def search_kinds(
	doctype,
	txt,
	searchfield,
	start,
	page_len,
	filters,
	*,
	as_dict=False,
	reference_doctype=None,
	ignore_user_permissions=False,
):
	"""Return a native Link selection with a contextual display title."""
	if doctype != KIND:
		raise frappe.PermissionError
	rows = frappe.get_list(
		KIND,
		filters=filters,
		fields=["name", "kind_name"],
		order_by="kind_name asc",
		limit_page_length=0,
		reference_doctype=reference_doctype,
	)
	query = txt.casefold()
	matches = []
	for row in rows:
		title = translate_title(KIND, row.kind_name) or row.name
		if any(query in value.casefold() for value in (row.name, row.kind_name or "", title)):
			matches.append({"name": row.name, "label": title} if as_dict else (row.name, title))
	start = cint(start)
	return matches[start : start + cint(page_len)]


def translate_response_kind_titles():
	for key, title in frappe.response.get("_link_titles", {}).items():
		if key.startswith(f"{KIND}::") and title:
			frappe.response["_link_titles"][key] = translate_title(KIND, title)


def set_labels(rows, fieldname, doctype):
	row_labels = labels(doctype, [row.get(fieldname) for row in rows])
	for row in rows:
		key = row.get(fieldname)
		row[f"{fieldname}_label"] = row_labels.get(key, key)


def labels(doctype, names):
	"""For callers that already checked access to the records carrying these links."""
	names = set(filter(None, names))
	if not names:
		return {}
	fieldname = TITLE_FIELDS[doctype]
	return {
		name: translate_title(doctype, title)
		for name, title in frappe.get_all(
			doctype, filters={"name": ("in", list(names))}, fields=["name", fieldname], as_list=True
		)
	}
