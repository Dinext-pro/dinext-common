"""Metadata-validated Personal Data Sources shared by exports and resource auditing."""

import re

import frappe
from frappe import _
from frappe.utils import cint

SOURCE = "Personal Data Source"
USER_RECORD = "User record"
DIRECT = "Direct User link"
THROUGH = "Intermediate link"
BATCH_SIZE = 100
MAX_CANDIDATES = 25000
_SCALAR = frozenset({
	"Data", "Small Text", "Text", "Date", "Datetime", "Time", "Duration", "Select",
	"Check", "Int", "Float", "Currency", "Percent", "Rating", "Phone",
})
_SENSITIVE = re.compile(
	r"password|passwd|passphrase|secret|token|credential|api_?key|private_?key|public_?key|"
	r"(^|_)(key|sid|otp|totp|pin|pwd|auth|authorization|cookie|session|salt|hash|signature)(_|$)|"
	r"recovery_?code|backup_?code|verification_?code|file_?url|attachment|парол|токен|секрет|ключ\b", re.I,
)


def selectable(field):
	return bool(
		field and field.fieldtype in _SCALAR and not field.get("is_virtual")
		and not field.get("hidden") and not field.get("mask")
		and not _SENSITIVE.search(field.fieldname) and not _SENSITIVE.search(field.get("label") or "")
	)


def _invalid():
	raise frappe.ValidationError(_("Review the DocType, user links and allowed fields in Personal Data Source."))


def _source_meta(doctype):
	if not isinstance(doctype, str) or not frappe.db.exists("DocType", doctype):
		_invalid()
	meta = frappe.get_meta(doctype)
	if meta.istable or meta.issingle or meta.get("is_virtual"):
		_invalid()
	return meta


def _valid_link(meta, fieldname, target):
	field = meta.get_field(fieldname)
	return bool(field and field.fieldtype == "Link" and not field.get("is_virtual") and field.options == target)


def validate_source(source):
	meta = _source_meta(source.source_doctype)
	if source.relation_type == USER_RECORD:
		if meta.name != "User" or source.link_field or source.intermediate_doctype or source.user_link_field:
			_invalid()
	elif source.relation_type == DIRECT:
		if not _valid_link(meta, source.link_field, "User") or source.intermediate_doctype or source.user_link_field:
			_invalid()
	elif source.relation_type == THROUGH:
		intermediate = _source_meta(source.intermediate_doctype)
		if not _valid_link(meta, source.link_field, intermediate.name) or not _valid_link(
			intermediate, source.user_link_field, "User"
		):
			_invalid()
	else:
		_invalid()

	names = [row.source_field for row in source.allowed_fields]
	if not names or len(names) != len(set(names)) or any(not selectable(meta.get_field(name)) for name in names):
		_invalid()
	return meta


def allowed_fieldnames(source):
	validate_source(source)
	return tuple(row.source_field for row in source.allowed_fields)


def sources_for_doctype(source_doctype=None):
	filters = {"enabled": 1}
	if source_doctype:
		filters["source_doctype"] = source_doctype
	return [frappe.get_doc(SOURCE, name) for name in frappe.get_all(
		SOURCE, filters=filters, pluck="name", order_by="name asc"
	)]


def _relation(source):
	table = frappe.qb.DocType(source.source_doctype)
	query = frappe.qb.from_(table)
	if source.relation_type == USER_RECORD:
		user_field = table.name
	elif source.relation_type == DIRECT:
		user_field = table[source.link_field]
	else:
		intermediate = frappe.qb.DocType(source.intermediate_doctype).as_("privacy_subject_link")
		query = query.join(intermediate).on(table[source.link_field] == intermediate.name)
		user_field = intermediate[source.user_link_field]
	return query, table, user_field


def subjects_for_documents(source, names):
	validate_source(source)
	names = tuple(dict.fromkeys(names))
	query, table, user_field = _relation(source)
	subjects = {}
	for start in range(0, len(names), BATCH_SIZE):
		rows = query.select(table.name, user_field).where(table.name.isin(names[start : start + BATCH_SIZE])).run()
		subjects.update((name, user) for name, user in rows if user)
	return subjects


def subject_for_document(source, doc):
	if doc.doctype != source.source_doctype or not doc.name:
		return None
	return subjects_for_documents(source, [doc.name]).get(doc.name)


def policy_description(source, meta):
	return (
		source.name, source.source_title, meta.name, source.relation_type, source.link_field,
		source.intermediate_doctype, source.user_link_field, cint(source.allow_self_service),
		[(row.source_field, meta.get_field(row.source_field).fieldtype, cint(meta.get_field(row.source_field).permlevel))
			for row in source.allowed_fields],
	)


def subject_pages(source, user, fields):
	"""Trusted candidates, restricted by the verified User link before reading selected fields."""
	query, table, user_field = _relation(source)
	query = query.select(table.name, table.modified, table.creation, *(table[name] for name in fields)).where(user_field == user)
	cursor = None
	seen = 0
	while True:
		page = query if cursor is None else query.where(table.name > cursor)
		rows = page.orderby(table.name).limit(BATCH_SIZE).run(as_dict=True)
		if not rows:
			return
		seen += len(rows)
		if seen > MAX_CANDIDATES:
			raise frappe.ValidationError(_("The personal data export exceeds the configured size limit."))
		yield rows
		cursor = rows[-1].name


def readable_names(doctype, names):
	try:
		return set(frappe.get_list(doctype, filters={"name": ["in", names]}, pluck="name", limit_page_length=len(names)))
	except frappe.PermissionError:
		frappe.clear_last_message()
		return set()


def authorized_rows(source, meta, user, *, include_values):
	fields = tuple(row.source_field for row in source.allowed_fields)
	granted = tuple(name for name in fields if cint(source.allow_self_service) and not cint(meta.get_field(name).permlevel))
	for rows in subject_pages(source, user, fields if include_values else ()):
		if granted == fields:
			# Every selected field is explicitly granted after the query proves the User link.
			for row in rows:
				yield row, fields
			continue
		readable = readable_names(meta.name, [row.name for row in rows])
		for row in rows:
			allowed = granted
			if row.name in readable:
				doc = frappe.get_doc(meta.name, row.name)
				if doc.has_permission("read", user=user):
					levels = set(doc.get_permlevel_access("read"))
					allowed = tuple(name for name in fields if (
						user == "Administrator" or not cint(meta.get_field(name).permlevel)
						or cint(meta.get_field(name).permlevel) in levels
					))
			if allowed:
				yield row, allowed
