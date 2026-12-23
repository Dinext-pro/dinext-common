"""Checklist permissions, parent validation and progress."""

from contextlib import nullcontext
from uuid import UUID, uuid4

import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.model.workflow import get_workflow, get_workflow_name
from frappe.utils import cint, now_datetime

from .schema import COUNT, DERIVED, DONE, EVENT, ITEMS, ITEM_TYPE, LISTS, STATUS, TOTAL, enabled_types, is_host

ITEM_SYSTEM_FIELDS = {"checklist_key", "completed_by", "completed_at"}
FIELD_PROPERTIES = {
	"fieldname", "fieldtype", "label", "options", "default", "description", "depends_on",
	"mandatory_depends_on", "read_only_depends_on", "reqd", "read_only", "in_list_view", "columns",
	"length", "precision", "no_copy", "allow_on_submit", "non_negative", "bold",
}
SECTION_FIELDS = {"Section Break", "Column Break"}
VALUE_EXCLUSIONS = set(no_value_fields) | {"Password", "Table", "Table MultiSelect"}


def policy(doc):
	hooks = frappe.get_hooks("checklist_document_policy", {})
	if handler := (hooks.get(doc.doctype) or [None])[-1]:
		return frappe.get_attr(handler)(doc)
	return {}


def mutation_context(doctype, name):
	hooks = frappe.get_hooks("checklist_document_context", {})
	if handler := (hooks.get(doctype) or [None])[-1]:
		return frappe.get_attr(handler)(name)
	return nullcontext()


def _level(meta, df, permission_type, parenttype=None):
	return not df.permlevel or df.permlevel in meta.get_permlevel_access(
		permission_type=permission_type, parenttype=parenttype
	)


def _parent_field_access(doc, right):
	for field in (LISTS, ITEMS):
		df = doc.meta.get_field(field)
		if not _level(doc.meta, df, right) or (right == "write" and df.read_only):
			return False
	return True


def _workflow_allows_edit(doc):
	if frappe.session.user == "Administrator" or not get_workflow_name(doc.doctype):
		return True
	workflow = get_workflow(doc.doctype)
	state = doc.get(workflow.workflow_state_field) or workflow.states[0].state
	roles = frappe.get_roles()
	return any(row.state == state and row.allow_edit in roles for row in workflow.states)


def _has_permission(doc, right):
	# A capability probe should not open an error dialog for read-only users.
	return doc.flags.ignore_permissions or frappe.has_permission(doc.doctype, right, doc=doc)


def rights(doc, *, enabled=None):
	if not is_host(doc.meta):
		return {"read": False, "edit": False, "add": False}
	limits = policy(doc)
	read = (
		limits.get("read", True) and _has_permission(doc, "read") and _parent_field_access(doc, "read")
	)
	edit = bool(
		read
		and cint(doc.docstatus) < 2
		and limits.get("edit", True)
		and _has_permission(doc, "write")
		and (cint(doc.docstatus) == 0 or _has_permission(doc, "submit"))
		and _parent_field_access(doc, "write")
		and (limits.get("managed") or _workflow_allows_edit(doc))
	)
	if enabled is None:
		enabled = doc.doctype in enabled_types()
	return {"read": bool(read), "edit": edit, "add": bool(edit and enabled), "managed": bool(limits.get("managed"))}


def progress(done=0, total=0):
	done, total = cint(done), cint(total)
	status = "Not Started" if not done else "Completed" if done == total else "In Progress"
	return {"done": done, "total": total, "status": status}


def summarize(doc, access):
	return {
		**progress(doc.get(DONE), doc.get(TOTAL)),
		"count": cint(doc.get(COUNT)),
		"can_edit": access["edit"],
		"can_add": access["add"],
	}


def get_item_fields(doc, access):
	meta = frappe.get_meta(ITEM_TYPE)
	fields = []
	for df in meta.fields:
		if (df.hidden or df.fieldname == "checklist_key" or
			df.fieldtype in VALUE_EXCLUSIONS - SECTION_FIELDS or df.get("is_virtual") or
			not _level(meta, df, "read", doc.doctype)):
			continue
		field = {key: df.get(key) for key in FIELD_PROPERTIES if df.get(key) is not None}
		field["read_only"] = int(not item_field_writable(doc, df, access, meta=meta))
		fields.append(field)
	return fields


def item_field_writable(doc, df, access, *, meta=None):
	if (
		not access["edit"] or df.read_only or df.hidden or df.get("is_virtual")
		or df.fieldname in ITEM_SYSTEM_FIELDS or df.fieldtype in VALUE_EXCLUSIONS
		or (cint(doc.docstatus) == 1 and not df.allow_on_submit)
	):
		return False
	meta = meta or frappe.get_meta(ITEM_TYPE)
	return _level(meta, df, "read", doc.doctype) and _level(meta, df, "write", doc.doctype)


def deny_edit():
	frappe.throw(_("You cannot change checklists on this document."), frappe.PermissionError)


def _key(raw):
	try:
		key = UUID(str(raw)).hex
	except (ValueError, AttributeError, TypeError):
		frappe.throw(_("Invalid checklist identifier."))
	return key


def clean_text(value, *, title=False):
	result = str(value or "").strip()
	if not result:
		frappe.throw(_("Enter a checklist name.") if title else _("Enter checklist item text."))
	if title and len(result) > 140:
		frappe.throw(_("A checklist name cannot exceed 140 characters."))
	return result


def _same(a, b):
	return (a if a not in ("", None) else None) == (b if b not in ("", None) else None)


def _business_fields():
	return [
		df for df in frappe.get_meta(ITEM_TYPE).fields
		if df.fieldtype not in VALUE_EXCLUSIONS and df.fieldname not in ITEM_SYSTEM_FIELDS and not df.get("is_virtual")
	]


def validate(doc, method=None):
	before = doc.get_doc_before_save()
	doc.flags.checklist_events = []
	if not (
		doc.get(LISTS) or doc.get(ITEMS) or (before and before.get(LISTS))
		or any(doc.get(key) for key in DERIVED)
	):
		return
	if not is_host(doc.meta):
		return

	lists, items = doc.get(LISTS, default=[]), doc.get(ITEMS, default=[])
	if not before and not doc.flags.checklist_carry_forward:
		# Frappe server-side copy_doc may include no_copy fields. Only a
		# revision service can create a parent with prepopulated lists.
		doc.set(LISTS, [])
		doc.set(ITEMS, [])
		for key in DERIVED:
			doc.set(key, None if key == STATUS else 0)
		return
	old_lists = {row.checklist_key: row for row in before.get(LISTS, default=[])} if before else {}
	old_items = {row.name: row for row in before.get(ITEMS, default=[])} if before else {}
	old_items_order = list(old_items)
	normalized_lists = {}
	names = set()
	new_keys = {_key(row.checklist_key) for row in lists} - old_lists.keys()
	retired_keys = set(frappe.get_all(
		EVENT,
		filters={"reference_doctype": doc.doctype, "reference_name": doc.name, "checklist_key": ["in", list(new_keys)]},
		pluck="checklist_key",
	)) if before and new_keys else set()
	field_defs = _business_fields()
	changed = False

	for row in lists:
		row.checklist_key = _key(row.checklist_key)
		row.title = clean_text(row.title, title=True)
		if row.checklist_key in normalized_lists or row.title.casefold() in names:
			frappe.throw(_("Checklist names must be unique in a document."))
		prior = old_lists.get(row.checklist_key)
		if (prior and prior.name != row.name) or (not prior and row.checklist_key in retired_keys):
			frappe.throw(_("Invalid checklist identifier."))
		if not prior or row.title != prior.title:
			changed = True
		normalized_lists[row.checklist_key] = row
		names.add(row.title.casefold())

	added = normalized_lists.keys() - old_lists.keys()
	changed = changed or list(normalized_lists) != list(old_lists) or [row.name for row in items] != old_items_order
	changes, pending = [], []
	as_new = {row.name for row in items if row.name and row.name not in old_items}
	existing = set(frappe.get_all(ITEM_TYPE, filters={"name": ["in", list(as_new)]}, pluck="name")) if as_new else set()
	seen = set()
	now = now_datetime()
	for row in items:
		row.checklist_key = _key(row.checklist_key)
		parent = normalized_lists.get(row.checklist_key)
		prior = old_items.get(row.name)
		if (
			not parent or row.name in seen or (prior and row.checklist_key != prior.checklist_key)
			or row.name in existing
		):
			frappe.throw(_("Invalid checklist item identifier."))
		seen.add(row.name)
		row.subject = clean_text(row.subject)
		row.completed = int(bool(cint(row.completed)))
		for df in field_defs:
			value = row.get(df.fieldname)
			if prior and not _same(value, prior.get(df.fieldname)):
				changes.append(df)
			elif not prior and not _same(value, df.default) and value not in (None, "", 0):
				changes.append(df)
		was_completed = cint(prior.completed) if prior else 0
		if was_completed != row.completed:
			row.completed_at = now if row.completed else None
			row.completed_by = frappe.session.user if row.completed else None
			pending.append({
				"checklist_key": row.checklist_key,
				"checklist_title": parent.title,
				"item_name": row.name,
				"item_subject": row.subject,
				"completed": row.completed,
				"actor": frappe.session.user,
				"occurred_at": now,
			})
		else:
			row.completed_at = prior.completed_at if was_completed else None
			row.completed_by = prior.completed_by if was_completed else None

	if changed or changes:
		if not before:
			if pending:
				deny_edit()
		else:
			access = rights(before)
			if not access["edit"] or (added and not access["add"]) or cint(doc.docstatus) == 2:
				deny_edit()
			if method == "before_update_after_submit" and (
				not before.meta.get_field(LISTS).allow_on_submit or not before.meta.get_field(ITEMS).allow_on_submit
			):
				deny_edit()
			if any(not item_field_writable(before, df, access) for df in changes):
				deny_edit()

	doc.flags.checklist_events = pending
	summary = progress(sum(row.completed for row in items), len(items))
	doc.set(COUNT, len(lists))
	doc.set(DONE, summary["done"])
	doc.set(TOTAL, summary["total"])
	doc.set(STATUS, summary["status"] if lists else None)


def carry_forward(source, destination):
	"""Copy structure only. Called by the owning revision service during insertion."""
	if not is_host(source.meta) or not is_host(destination.meta) or not source.get(LISTS):
		return
	mapped = {}
	for row in source.get(LISTS):
		key = uuid4().hex
		mapped[row.checklist_key] = key
		destination.append(LISTS, {"title": row.title, "checklist_key": key})
	fields = [df.fieldname for df in _business_fields() if df.fieldname != "completed" and not df.no_copy]
	for row in source.get(ITEMS):
		destination.append(ITEMS, {
			"checklist_key": mapped[row.checklist_key],
			**{key: row.get(key) for key in fields},
		})
	destination.flags.checklist_carry_forward = True


def fingerprint_exclusions(doc):
	if isinstance(doc, dict):
		has_lists = doc.get(LISTS)
	else:
		has_lists = getattr(doc, LISTS, None)
	return {
		*DERIVED, f"{ITEMS}.completed_at", f"{ITEMS}.completed_by",
		*(() if has_lists else (LISTS, ITEMS)),
	}
