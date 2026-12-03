"""Preserve configured deletion history and serialize User deletion with new sessions."""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, time_diff_in_seconds

SNAPSHOT = "Information Security Snapshot"

_IDENTITY_FIELDS = ("name", "docstatus", "creation", "modified", "owner", "modified_by")
_BUSINESS_NAMES = frozenset(
	{
		"project_name",
		"task_name",
		"item_name",
		"customer_name",
		"supplier_name",
		"company_name",
		"title",
		"subject",
	}
)
_SCALAR_TYPES = frozenset(
	{
		"Check",
		"Int",
		"Float",
		"Currency",
		"Percent",
		"Rating",
		"Duration",
		"Date",
		"Datetime",
		"Time",
		"Link",
		"Dynamic Link",
		"Select",
	}
)
_TABLE_TYPES = frozenset({"Table", "Table MultiSelect"})
_PRIVATE_FIELD = re.compile(
	r"(^|_)(password|passphrase|pin|key|secret|token|credential|otp|cookie|csrf|bearer|session|"
	r"authorization|signature|private|encrypted|hash|salt|certificate)(_|$)",
	re.IGNORECASE,
)
_HISTORY_FIELDS = {
	"Activity Log": ("operation", "status", "user"),
	"Comment": ("comment_type",),
	"Communication": ("communication_type", "sent_or_received", "status"),
	"ToDo": ("status", "allocated_to", "assigned_by"),
	"View Log": ("viewed_by",),
}
_INELIGIBLE_ARCHIVE_TYPES = frozenset(
	{
		"DocType",
		"Deleted Document",
		"Version",
		"User",
		"File",
		"Sessions",
		"Error Log",
		"Access Log",
		"Email Queue",
		"SMS Log",
		"Activity Log",
		"View Log",
		"Comment",
		"Communication",
		"LDAP Settings",
		"Social Login Key",
		"OAuth Client",
		"OAuth Authorization Code",
		"OAuth Bearer Token",
		"Token Cache",
		"Audit Event Intake",
		"Audit Entity Identity",
		"Audit Journal Generation",
		"Audit Journal State",
		"Application Audit Event",
		"Administrative Audit Event",
		"Role",
		"User Permission",
		"Custom Role",
		"Custom DocPerm",
		"Email Account",
	}
)


def _eligible_field(field):
	return (
		field.fieldname
		and not _PRIVATE_FIELD.search(field.fieldname)
		and not cint(field.get("permlevel"))
		and not cint(field.get("is_virtual"))
		and not cint(field.get("masked"))
		and not cint(field.get("hidden"))
	)


def _projectable_fields(meta):
	return set(_IDENTITY_FIELDS) | {
		field.fieldname
		for field in meta.fields
		if _eligible_field(field)
		and (
			field.fieldtype in _SCALAR_TYPES
			or (field.fieldtype == "Data" and field.fieldname in _BUSINESS_NAMES)
		)
	}


def _table_fields(meta):
	return {
		field.fieldname: field.options
		for field in meta.fields
		if _eligible_field(field) and field.fieldtype in _TABLE_TYPES and field.options
	}


def _value(value):
	if value is None or isinstance(value, (bool, int)):
		return value
	if isinstance(value, float):
		return value if math.isfinite(value) else None
	if isinstance(value, (datetime, date, time)):
		return value.isoformat()
	if isinstance(value, (Decimal, timedelta)):
		return str(value)
	if isinstance(value, str):
		return value[:300]
	return None


def project_document(doc, meta, *, get_meta=None):
	get_meta = get_meta or frappe.get_meta
	result = {
		field: _value(value)
		for field in sorted(_projectable_fields(meta))
		if (value := doc.get(field)) is not None
	}
	for field, child_type in sorted(_table_fields(meta).items()):
		if rows := doc.get(field):
			child_meta = get_meta(child_type)
			result[field] = [project_document(row, child_meta, get_meta=get_meta) for row in rows]
	return result


def _field_changes(rows, allowed):
	return [
		[row[0], _value(row[1]), _value(row[2])]
		for row in _array(rows)
		if isinstance(row, list) and len(row) == 3 and isinstance(row[0], str) and row[0] in allowed
	]


def _array(value):
	return value if isinstance(value, list) else []


def project_version(data, meta, *, get_meta=None):
	get_meta = get_meta or frappe.get_meta
	tables = _table_fields(meta)
	result = {}
	if changed := _field_changes(data.get("changed"), _projectable_fields(meta)):
		result["changed"] = changed
	for operation in ("added", "removed"):
		rows = [
			[row[0], project_document(row[1], get_meta(tables[row[0]]), get_meta=get_meta)]
			for row in _array(data.get(operation))
			if isinstance(row, list)
			and len(row) == 2
			and isinstance(row[0], str)
			and row[0] in tables
			and isinstance(row[1], dict)
		]
		if rows:
			result[operation] = rows
	row_changes = []
	for row in _array(data.get("row_changed")):
		if not (isinstance(row, list) and len(row) == 4 and isinstance(row[0], str) and row[0] in tables):
			continue
		if changes := _field_changes(row[3], _projectable_fields(get_meta(tables[row[0]]))):
			row_changes.append([row[0], _value(row[1]), _value(row[2]), changes])
	if row_changes:
		result["row_changed"] = row_changes
	return result


def is_supported_archive_type(doctype, meta):
	return bool(
		doctype not in _INELIGIBLE_ARCHIVE_TYPES
		and not doctype.startswith("Information Security ")
		and not any(cint(getattr(meta, name, 0)) for name in ("istable", "issingle", "is_virtual"))
	)


def _related_records(table, doc, type_field, name_field, extra_fields):
	filters = {type_field: doc.doctype, name_field: doc.name, "creation": (">=", doc.creation)}
	return frappe.db.get_values(
		table,
		filters,
		["name", "creation", "owner", *extra_fields],
		as_dict=True,
		for_update=True,
		order_by="creation asc, name asc",
	)


def _versions(doc):
	result = []
	for row in _related_records("Version", doc, "ref_doctype", "docname", ("data",)):
		try:
			data = json.loads(row.data or "{}")
		except (TypeError, ValueError):
			data = {}
		result.append(
			{
				"name": row.name,
				"creation": _value(row.creation),
				"owner": row.owner,
				"changes": project_version(data, doc.meta) if isinstance(data, dict) else {},
			}
		)
	return result


def _history(doc):
	result = {}
	for table, fields in _HISTORY_FIELDS.items():
		type_field = "reference_type" if table == "ToDo" else "reference_doctype"
		rows = _related_records(table, doc, type_field, "reference_name", fields)
		if table == "Activity Log":
			rows.extend(_related_records(table, doc, "timeline_doctype", "timeline_name", fields))
		if rows:
			projected = {row.name: {field: _value(value) for field, value in row.items()} for row in rows}
			result[table] = sorted(projected.values(), key=lambda row: (row["creation"], row["name"]))
	return result


def preserve_before_delete(doc, method=None):
	from dinext_common.infosec import settings

	if (
		not settings.is_enabled()
		or not is_supported_archive_type(doc.doctype, doc.meta)
		or not settings.archives(doc.doctype)
	):
		return
	# Native on_trash methods may already have modified the in-memory document.
	saved = frappe.get_doc(doc.doctype, doc.name, for_update=True)
	doc.flags.information_security_snapshot = {
		"target_type": doc.doctype,
		"target_name": str(doc.name),
		"document_created_at": saved.creation,
		"deleted_by": frappe.session.user,
		"snapshot_json": frappe.as_json(project_document(saved, saved.meta), indent=None),
		"versions_json": frappe.as_json(_versions(saved), indent=None),
		"history_json": frappe.as_json(_history(saved), indent=None),
	}


def persist_snapshot(doc, method=None):
	from dinext_common.infosec import identity, recorder

	if not (snapshot := doc.flags.pop("information_security_snapshot", None)):
		return
	snapshot_id = str(uuid4())
	frappe.get_doc(
		{
			"doctype": SNAPSHOT,
			"name": snapshot_id,
			"deleted_at": datetime.now(timezone.utc).replace(tzinfo=None),
			**snapshot,
		}
	).db_insert()
	recorder.record_change(
		recorder.make_event(
			"object.delete",
			"success",
			actor=snapshot["deleted_by"],
			target_type=doc.doctype,
			target_name=str(doc.name),
			target_kind="document",
			target_creation=snapshot["document_created_at"],
			context=identity.deleted_target_context(doc),
			details={"operation": "delete", "snapshot_id": snapshot_id},
		)
	)


def get_snapshot(snapshot_id):
	"""Return the authorized projection to the separately guarded management service."""
	fields = (
		"target_type",
		"target_name",
		"document_created_at",
		"deleted_at",
		"deleted_by",
		"snapshot_json",
		"versions_json",
		"history_json",
	)
	row = frappe.db.get_value(SNAPSHOT, snapshot_id, list(fields), as_dict=True)
	if not row:
		raise frappe.DoesNotExistError(SNAPSHOT)
	return {
		"snapshot_id": snapshot_id,
		**{field: _value(row[field]) for field in fields if not field.endswith("_json")},
		**{field: json.loads(row[f"{field}_json"]) for field in ("snapshot", "versions", "history")},
	}


def expire_snapshots(cutoff):
	filters = {"deleted_at": ("<", cutoff)}
	count = frappe.db.count(SNAPSHOT, filters)
	if count:
		frappe.db.delete(SNAPSHOT, filters)
	return count


def ensure_session_index():
	frappe.db.add_index("Sessions", ["user", "lastupdate"], "dinext_session_user_update_index")


class _AccountBusy(Exception):
	pass


class ActiveUserSessions(frappe.ValidationError):
	pass


def _account_lock_key(user):
	namespace = frappe.conf.db_name or frappe.local.site
	digest = sha256(f"dinext-infosec:{namespace}:{user.casefold()}".encode()).digest()
	if frappe.db.db_type == "postgres":
		return int.from_bytes(digest[:8], "big", signed=True)
	return f"dinext-infosec-{digest.hex()[:48]}"


def _account_lock(user, *, acquire):
	"""A connection-level lock survives Frappe's Session.start commit."""
	key = _account_lock_key(user)
	if frappe.db.db_type == "postgres":
		name = "pg_try_advisory_lock" if acquire else "pg_advisory_unlock"
		args = (key,)
	else:
		name = "GET_LOCK" if acquire else "RELEASE_LOCK"
		args = (key, 0) if acquire else (key,)
	return bool(frappe.qb.select(frappe.qb.functions(name, *args)).run()[0][0])


def _current_user_status(user):
	try:
		return frappe.db.get_value("User", user, "enabled", for_update=True, wait=False)
	except (frappe.QueryTimeoutError, frappe.QueryDeadlockError) as error:
		raise _AccountBusy from error


def guard_session_admission(login_manager):
	from dinext_common.infosec import settings

	user = login_manager.user
	if not user or user == "Guest" or not settings.is_enabled():
		return
	try:
		if not _current_user_status(user) or not _account_lock(user, acquire=True):
			raise _AccountBusy
	except _AccountBusy:
		frappe.throw(_("User is unavailable for sign-in."), frappe.AuthenticationError)
	frappe.local.information_security_session_admission = user


def _release_account_lock(user):
	try:
		_account_lock(user, acquire=False)
	except Exception:
		# Closing the request's database connection also releases advisory locks.
		frappe.logger("dinext_infosec").exception("Could not release account lock")


def release_session_admission(login_manager=None):
	user = getattr(frappe.local, "information_security_session_admission", None)
	if user and (login_manager is None or user == login_manager.user):
		frappe.local.information_security_session_admission = None
		_release_account_lock(user)


def _has_active_session(user):
	from frappe.sessions import get_expired_threshold, get_expiry_in_seconds

	session = frappe.qb.DocType("Sessions")
	rows = (
		frappe.qb.from_(session).select(session.sid, session.lastupdate)
		.where(session.user == user).for_update().run(as_dict=True)
	)
	cutoff = get_datetime(get_expired_threshold())
	for row in rows:
		if row.lastupdate and row.lastupdate >= cutoff:
			return True
		# Cached sessions retain the timeout they had when originally issued.
		data = (frappe.cache.hget("session", row.sid) or {}).get("data") or {}
		if last_updated := data.get("last_updated"):
			session_end = data.get("session_end")
			within_timeout = time_diff_in_seconds(frappe.utils.now(), last_updated) <= get_expiry_in_seconds(
				data.get("session_expiry")
			)
			if within_timeout and (not session_end or datetime.now(timezone.utc) <= datetime.fromisoformat(session_end)):
				return True
	return False


def begin_user_deletion(user):
	# Native delete_doc already holds the User row lock and has checked permission.
	if not _account_lock(user, acquire=True):
		frappe.throw(_("User is being signed in. Try deletion again."), frappe.QueryTimeoutError)
	try:
		if _has_active_session(user):
			frappe.throw(_("End the active sessions before deleting this user."), ActiveUserSessions)
	except Exception:
		_release_account_lock(user)
		raise
	frappe.db.after_rollback.add(lambda: _release_account_lock(user))


def finish_user_deletion(user):
	frappe.db.after_commit.add(lambda: _release_account_lock(user))
