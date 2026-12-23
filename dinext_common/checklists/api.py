"""Frappe entry points for checklists in Desk and integrated views."""

from collections import Counter
from uuid import uuid4

import frappe
from frappe import _
from frappe.utils import cint, get_datetime

from .model import (
	clean_text, deny_edit, get_item_fields, item_field_writable, mutation_context, progress, rights, summarize,
)
from .schema import COUNT, EVENT, ITEMS, ITEM_TYPE, LISTS, TEMPLATE, enabled_types, is_host


def _object(value):
	if isinstance(value, str):
		value = frappe.parse_json(value)
	if not isinstance(value, dict):
		frappe.throw(_("Invalid checklist data."))
	return value


def _rows(data, key):
	rows = data.get(key)
	if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
		frappe.throw(_("Invalid checklist data."))
	return rows


def _require_read(access):
	if not access["read"]:
		frappe.throw(_("You cannot read checklists on this document."), frappe.PermissionError)


def _require_saved(doctype, name, *, lock=False):
	if not is_host(frappe.get_meta(doctype)):
		frappe.throw(_("Checklists are unavailable for document type {0}.").format(doctype))
	return frappe.get_doc(doctype, name, for_update=lock)


def _detail(doc, access):
	_require_read(access)
	fields = get_item_fields(doc, access)
	readable = {field["fieldname"] for field in fields}
	rows = [
		{
			"name": row.name,
			"checklist_key": row.checklist_key,
			**{key: row.get(key) for key in readable},
		}
		for row in doc.get(ITEMS)
	]
	totals = Counter(row.checklist_key for row in doc.get(ITEMS))
	done = Counter(row.checklist_key for row in doc.get(ITEMS) if cint(row.completed))
	return {
		"summary": summarize(doc, access),
		"managed": access["managed"],
		"has_history": bool(frappe.db.exists(EVENT, {"reference_doctype": doc.doctype, "reference_name": doc.name})),
		"modified": doc.modified,
		"fields": fields,
		"lists": [{
			"name": row.name, "checklist_key": row.checklist_key, "title": row.title,
			**progress(done[row.checklist_key], totals[row.checklist_key]),
		} for row in doc.get(LISTS)],
		"items": rows,
	}


@frappe.whitelist(methods=["GET"])
def detail(doctype: str, name: str):
	doc = _require_saved(doctype, name)
	return _detail(doc, rights(doc))


@frappe.whitelist(methods=["GET"])
def history(doctype: str, name: str, before: str | None = None):
	doc = _require_saved(doctype, name)
	access = rights(doc)
	_require_read(access)
	readable = {df["fieldname"] for df in get_item_fields(doc, access)}
	fields = ["name", "checklist_key", "checklist_title", "item_name", "completed", "actor", "occurred_at"]
	if "subject" in readable:
		fields.append("item_subject")
	filters = {"reference_doctype": doc.doctype, "reference_name": doc.name}
	if before:
		event = frappe.db.get_value(EVENT, {**filters, "name": before}, ["occurred_at", "name"], as_dict=True)
		if not event:
			frappe.throw(_("Invalid checklist history cursor."))
		table = frappe.qb.DocType(EVENT)
		query = frappe.qb.from_(table).select(*(table[field] for field in fields))
		for key, value in filters.items():
			query = query.where(table[key] == value)
		rows = query.where(
			(table.occurred_at < event.occurred_at)
			| ((table.occurred_at == event.occurred_at) & (table.name < event.name))
		).orderby(table.occurred_at, table.name, order=frappe.qb.desc).limit(101).run(as_dict=True)
	else:
		rows = frappe.get_all(EVENT, filters=filters, fields=fields, order_by="occurred_at desc, name desc", limit=101)
	return {"events": rows[:100], "next": rows[99].name if len(rows) > 100 else None}


@frappe.whitelist(methods=["GET"])
def templates(doctype: str, name: str):
	doc = _require_saved(doctype, name)
	if not rights(doc)["add"]:
		deny_edit()
	candidates = frappe.get_all(TEMPLATE, filters={"enabled": 1}, pluck="name", order_by="template_name")
	rows = frappe.get_all(
		"Checklist DocType", filters={"parenttype": TEMPLATE, "parentfield": "reference_doctypes"},
		fields=["parent", "reference_doctype"],
	)
	restricted = {row.parent for row in rows}
	allowed = {row.parent for row in rows if row.reference_doctype == doctype}
	return [template for template in candidates if template not in restricted or template in allowed]


@frappe.whitelist(methods=["GET"])
def prepare_list(doctype: str, name: str, title: str, template: str | None = None):
	doc = _require_saved(doctype, name)
	if not rights(doc)["add"]:
		deny_edit()
	title = clean_text(title, title=True)
	key = uuid4().hex
	items = []
	if template:
		source = frappe.get_doc(TEMPLATE, template)
		if not source.enabled or (
			source.reference_doctypes and doctype not in {row.reference_doctype for row in source.reference_doctypes}
		):
			frappe.throw(_("This checklist template is unavailable."))
		items = [{"checklist_key": key, "subject": row.subject, "completed": 0} for row in source.items]
	titles = {row.title.casefold() for row in doc.get(LISTS)}
	if template and title.casefold() in titles:
		seed, count = title, 1
		while title.casefold() in titles:
			count += 1
			suffix = f" ({count})"
			title = seed[:140-len(suffix)] + suffix
	return {"list": {"checklist_key": key, "title": title}, "items": items}


def check_version(doc, expected_modified):
	if not expected_modified or get_datetime(expected_modified) != get_datetime(doc.modified):
		frappe.throw(_("The document changed. Reload the checklists and try again."), frappe.TimestampMismatchError)


def apply_changes(doc, data):
	"""Apply the editor projection to a locked document without replacing other fields."""
	access = rights(doc)
	if not access["edit"]:
		deny_edit()
	data = _object(data)
	old_lists = {row.checklist_key: row for row in doc.get(LISTS)}
	lists = []
	for values in _rows(data, "lists"):
		key = values.get("checklist_key")
		if not isinstance(key, str):
			frappe.throw(_("Invalid checklist identifier."))
		old = old_lists.get(key)
		if not old and not access["add"]:
			deny_edit()
		lists.append({"name": old.name if old else None, "checklist_key": key, "title": values.get("title")})

	meta = frappe.get_meta(ITEM_TYPE)
	writable = {df.fieldname for df in meta.fields if item_field_writable(doc, df, access, meta=meta)}
	old_items = {row.name: row for row in doc.get(ITEMS)}
	items = []
	for values in _rows(data, "items"):
		name = values.get("name")
		old = old_items.get(name) if isinstance(name, str) else None
		if name and not old:
			frappe.throw(_("Invalid checklist item identifier."))
		row = old.as_dict() if old else {}
		row.update({key: value for key, value in values.items() if key in writable})
		row["checklist_key"] = values.get("checklist_key")
		items.append(row)

	doc.set(LISTS, lists)
	doc.set(ITEMS, items)
	for table in (LISTS, ITEMS):
		for idx, row in enumerate(doc.get(table), 1):
			row.idx = idx


def _save_checklists(doc):
	"""Allow checklist-only saves when an unchanged parent Link target is missing."""
	get_invalid_links = doc.get_invalid_links

	def check_links(*args, **kwargs):
		previous = doc.get_doc_before_save()
		if previous is None:
			return get_invalid_links(*args, **kwargs)

		link_values = {field.fieldname: doc.get(field.fieldname) for field in doc.meta.get_link_fields()}
		invalid, cancelled = get_invalid_links(*args, **kwargs)

		unresolved = []
		for link in invalid:
			fieldname, value, _message = link
			if fieldname in link_values and previous.get(fieldname) == link_values[fieldname] == value:
				# Native validation may clear the Link field when its target is missing.
				doc.set(fieldname, value)
			else:
				unresolved.append(link)
		return unresolved, cancelled

	# Keep the filter on this parent instance so Frappe still validates every child row.
	instance_check = vars(doc).get("get_invalid_links")
	doc.get_invalid_links = check_links
	try:
		doc.save()
	finally:
		if instance_check is None:
			vars(doc).pop("get_invalid_links", None)
		else:
			doc.get_invalid_links = instance_check


@frappe.whitelist(methods=["POST"])
def save(doctype: str, name: str, expected_modified: str, data):
	with mutation_context(doctype, name):
		doc = _require_saved(doctype, name, lock=True)
		check_version(doc, expected_modified)
		apply_changes(doc, data)
		_save_checklists(doc)
		return _detail(doc, rights(doc))


def summaries(doctype, names, *, list_checked=False):
	"""Return metadata for a board page without sending any checklist rows."""
	if not names or not is_host(frappe.get_meta(doctype)):
		return {}
	if not list_checked:
		names = frappe.get_list(doctype, filters={"name": ["in", names]}, pluck="name", limit_page_length=0)
	enabled = doctype in enabled_types()
	records = frappe.get_all(doctype, filters={"name": ["in", names]}, fields=["*"], limit_page_length=0)
	needs_full_document = (
		doctype in frappe.get_hooks("has_permission", {})
		or doctype in frappe.get_hooks("final_has_permission", {})
	)
	result = {}
	for record in records:
		if not enabled and not record.get(COUNT):
			continue
		# Custom permission hooks can inspect native child fields.
		if needs_full_document:
			doc = frappe.get_doc(doctype, record.name)
		else:
			doc = frappe.get_doc({"doctype": doctype, **record})
		access = rights(doc, enabled=enabled)
		if access["read"]:
			result[record.name] = summarize(doc, access)
	return result


@frappe.whitelist(methods=["GET"])
def board_summaries(doctype: str, names):
	if isinstance(names, str):
		names = frappe.parse_json(names)
	if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
		frappe.throw(_("Invalid checklist data."))
	return summaries(doctype, names)
