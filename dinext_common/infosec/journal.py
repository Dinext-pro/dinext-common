import base64
import json
from contextlib import contextmanager, suppress
from datetime import timedelta
from typing import TypedDict

import frappe
from frappe import _
from frappe.database import get_db
from frappe.query_builder import DocType, Order

from dinext_common.infosec.context import ID_FILTERS, valid_correlation, validate_context
from dinext_common.infosec.events import (
	ADMINISTRATIVE,
	APPLICATION,
	EVENT_ID,
	LEGACY_SCHEMA_VERSION,
	SCHEMA_VERSION,
	STREAMS,
	AuditConflict,
	AuditEvent,
	AuditUnavailable,
	clean_details,
	digest,
	event_definition,
	packed,
	utc,
	utc_now,
	value_text,
)

INTAKE = "Audit Event Intake"
GENERATION = "Audit Journal Generation"
STATE = "Audit Journal State"
JOURNALS = {APPLICATION: "Application Audit Event", ADMINISTRATIVE: "Administrative Audit Event"}
_CONTEXT_COLUMNS = ("investigation_context", *ID_FILTERS)
_EVENT_FIELDS = (
	"occurred_at", "actor", "kind", "outcome", "target_type", "target_name", "source", "session_id",
	"request_id", "details", "workstation_id", "external_id", "schema_version", "occurrence_supplied",
	"received_at", "site", "instance_id", "node", "app_version", *_CONTEXT_COLUMNS,
)
_FILTER_FIELDS = frozenset({
	"event_id", "actor", "kind", "outcome", "target_type", "target_name", "source", "session_id",
	"request_id", "generation", *ID_FILTERS,
})
_PROJECTION_FIELDS = ("occurred_at", "actor", "kind", "outcome", "target_type", "target_name", "source",
	"session_id", "request_id", "details", "generation", "received_at", "site", "instance_id", "node",
	"app_version", "schema_version", "workstation_id", "investigation_context")


class JournalPage(TypedDict):
	rows: list[dict]
	next_cursor: str | None


@contextmanager
def independent_transaction():
	config = frappe.conf
	connection = get_db(
		socket=config.db_socket, host=config.db_host, port=config.db_port,
		user=config.db_name, password=config.db_password, cur_db_name=config.db_name,
	)
	request_db = frappe.local.db
	frappe.local.db = connection
	try:
		yield
		connection.commit()
	except Exception:
		with suppress(Exception):
			if connection._conn:
				connection.rollback()
		raise
	finally:
		frappe.local.db = request_db
		with suppress(Exception):
			connection.close()


def check_stream(stream):
	if not isinstance(stream, str) or stream not in JOURNALS:
		raise frappe.ValidationError(_("Unknown audit journal stream."))
	return stream


def _db_time(value):
	return utc(value).replace(tzinfo=None)


def insert_row(doctype, name, values, *, once=False):
	now = _db_time(utc_now())
	row = dict(name=name, creation=now, modified=now, owner="Administrator", modified_by="Administrator",
		docstatus=0, idx=0, **values)
	query = frappe.qb.into(DocType(doctype)).columns(*row).insert(*row.values())
	if not once:
		query.run()
		return True
	# A savepoint allows checking the unique key after a PostgreSQL duplicate.
	frappe.db.savepoint("audit_insert")
	try:
		query.run()
	except Exception as error:
		frappe.db.rollback(save_point="audit_insert")
		frappe.db.release_savepoint("audit_insert")
		if not frappe.db.is_primary_key_violation(error):
			raise
		return False
	frappe.db.release_savepoint("audit_insert")
	return True


def _event_values(event):
	values = event.envelope()
	values["occurred_at"] = _db_time(event.occurred_at)
	values["received_at"] = _db_time(event.received_at)
	values["details"] = packed(event.details)
	context = event.context or {}
	values["investigation_context"] = packed(context) if context else None
	values.update({field: _context_index(field, context.get(field)) for field in ID_FILTERS})
	return {field: values[field] for field in _EVENT_FIELDS}


def _context_index(field, value):
	# An encoded gateway ID retains exact matching on case-insensitive databases.
	return digest(value) if field == "gateway_request_id" and value else value


def _stored_context(version, value):
	if version == LEGACY_SCHEMA_VERSION:
		return None
	if version == SCHEMA_VERSION:
		return validate_context(json.loads(value or "null"))
	raise frappe.ValidationError(_("Invalid audit event."))


def accept(event):
	row = _event_values(event) | {
		"stream": event.stream, "fingerprint": event.fingerprint, "status": "Pending",
		"accepted_at": _db_time(utc_now()),
	}
	if not insert_row(INTAKE, event.event_id, row, once=True):
		prior = frappe.db.get_value(INTAKE, event.event_id, "fingerprint", for_update=True)
		if prior != event.fingerprint:
			raise AuditConflict(_("Conflicting audit event identifier."))
	return event.event_id


def _row_event(row, stream):
	fields = {field: row[field] for field in _EVENT_FIELDS if field not in ("details", *_CONTEXT_COLUMNS)}
	_, allowed = event_definition(fields["kind"], replay=True)
	return AuditEvent(
		**(fields | {"occurred_at": utc(fields["occurred_at"]), "received_at": utc(fields["received_at"]),
			"occurrence_supplied": bool(
			fields["occurrence_supplied"]
		)}),
		event_id=row["name"], stream=stream, details=clean_details(json.loads(row["details"]), allowed),
		context=_stored_context(fields["schema_version"], row["investigation_context"]),
	)


def _database_event(event_id):
	with independent_transaction():
		row = frappe.db.get_value(
			INTAKE, event_id, ["status", "stream", *_EVENT_FIELDS], as_dict=True,
		)
		if row:
			if row["status"] == "Published":
				stored = frappe.db.get_value(JOURNALS[row["stream"]], event_id, list(_EVENT_FIELDS), as_dict=True)
				if stored:
					return _row_event(stored | {"name": event_id}, row["stream"])
			if row["status"] == "Pending":
				return _row_event(row | {"name": event_id}, row["stream"])
	return None


def get_event(event_id):
	from dinext_common.infosec.recorder import reserve_event

	if not isinstance(event_id, str) or not EVENT_ID.fullmatch(event_id):
		return None
	database_error = None
	try:
		event = _database_event(event_id)
	except Exception as error:
		database_error = error
	else:
		if event is not None:
			return event
	try:
		event = reserve_event(event_id)
	except (OSError, ValueError, TypeError, KeyError, frappe.ValidationError) as error:
		raise AuditUnavailable(_("Audit storage is unavailable.")) from error
	if event is None and database_error is not None:
		raise AuditUnavailable(_("Audit storage is unavailable.")) from database_error
	return event


def pending_collection(limit):
	"""Read both delivery states before contacting the receiver."""
	table = DocType(INTAKE)
	candidates = (
		frappe.qb.from_(table).select(table.name, table.status, table.stream, table.accepted_at,
			*(table[field] for field in _EVENT_FIELDS))
		.where(table.collected_at.isnull()).orderby(table.accepted_at, table.name).limit(limit)
	)
	with independent_transaction():
		waiting = {}
		for status in ("Pending", "Published"):
			rows = candidates.where(table.status == status).run(as_dict=True)
			waiting.update((row.name, row) for row in rows)
		queue = sorted(waiting.values(),
			key=lambda row: (row.accepted_at is not None, row.accepted_at, row.name))[:limit]
		published = {}
		for stream, doctype in JOURNALS.items():
			names = [row.name for row in queue if row.status == "Published" and row.stream == stream]
			if names:
				rows = frappe.db.get_values(doctype, {"name": ["in", names]}, ["name", *_EVENT_FIELDS],
					as_dict=True, order_by=None)
				published.update((row.name, row) for row in rows)

	for candidate in queue:
		row = candidate if candidate.status == "Pending" else published.get(candidate.name)
		if row is not None:
			try:
				event = _row_event(row, candidate.stream)
			except (TypeError, ValueError, KeyError, frappe.ValidationError):
				pass
			else:
				yield event
				continue
		event = get_event(candidate.name)
		if event is not None:
			yield event


def mark_collected(event_ids):
	if not event_ids:
		return
	table = DocType(INTAKE)
	with independent_transaction():
		(
			frappe.qb.update(table).set(table.collected_at, _db_time(utc_now()))
			.where(table.name.isin(event_ids)).where(table.collected_at.isnull()).run()
		)


def open_generation(stream, number, *, now=None):
	name = f"{stream}-{number:020d}"
	insert_row(GENERATION, name, {
		"stream": stream, "generation_number": number, "status": "Open", "event_count": 0,
		"opened_at": _db_time(now or utc_now()),
	}, once=True)
	return name


def ensure_storage():
	frappe.db.add_index(INTAKE, ["collected_at", "status", "accepted_at", "name"], "audit_intake_collector_index")
	for stream in STREAMS:
		name = open_generation(stream, 1)
		insert_row(STATE, stream, {"generation": name}, once=True)
	insert_row(STATE, "integrity", {}, once=True)


def generation_state(stream, *, lock=False):
	check_stream(stream)
	name = frappe.db.get_value(STATE, stream, "generation", for_update=lock)
	if not name:
		raise AuditUnavailable(_("Audit storage is unavailable."))
	return frappe.db.get_value(GENERATION, name, "*", as_dict=True, for_update=lock)


def publish(event, generation, sequence):
	insert_row(JOURNALS[event.stream], event.event_id, _event_values(event) | {
		"generation": generation, "event_sequence": sequence,
	})
	frappe.db.set_value(INTAKE, event.event_id, {
		**dict.fromkeys(_EVENT_FIELDS), "generation": generation, "status": "Published",
		"occurrence_supplied": 0, "schema_version": 0,
	}, update_modified=False)


def drain(stream, *, limit=250, capacity=None):
	generation = generation_state(stream, lock=True)
	if generation["status"] != "Open":
		return 0
	count = generation["event_count"]
	batch = max(0, min(limit, capacity - count)) if capacity is not None else limit
	if not batch:
		return 0
	table = DocType(INTAKE)
	rows = (
		frappe.qb.from_(table).select(table.name, *(table[field] for field in _EVENT_FIELDS))
		.where(table.stream == stream).where(table.status == "Pending")
		.orderby(table.accepted_at, table.name).limit(batch).run(as_dict=True)
	)
	last = generation["last_occurred_at"]
	for row in rows:
		publish(_row_event(row, stream), generation["name"], count + 1)
		count += 1
		retention_time = max(row["occurred_at"], row["received_at"])
		if last is None or retention_time > last:
			last = retention_time
	if rows:
		frappe.db.set_value(GENERATION, generation["name"], {
			"event_count": count, "last_occurred_at": last,
		}, update_modified=False)
	return len(rows)


def _date_bound(value, *, upper=False):
	if value in (None, ""):
		return None
	instant = _db_time(value)
	if upper and isinstance(value, str) and len(value) == 10:
		return instant + timedelta(days=1), False
	return instant, True


def _decode_cursor(cursor):
	if not cursor:
		return None
	try:
		if not isinstance(cursor, str) or len(cursor) > 240:
			raise ValueError
		value = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
		if not isinstance(value, list) or len(value) != 2 or not isinstance(value[1], str):
			raise ValueError
		if not EVENT_ID.fullmatch(value[1]):
			raise ValueError
		return _db_time(value[0]), value[1]
	except (ValueError, TypeError):
		raise frappe.ValidationError(_("Invalid audit journal cursor.")) from None


def _filters(filters):
	if isinstance(filters, str):
		try:
			filters = json.loads(filters)
		except ValueError:
			raise frappe.ValidationError(_("Invalid audit journal filters.")) from None
	if filters is None:
		filters = {}
	if not isinstance(filters, dict) or not filters.keys() <= _FILTER_FIELDS | {"from_date", "to_date", "limit"}:
		raise frappe.ValidationError(_("Invalid audit journal filters."))
	try:
		limit = int(filters.get("limit") or 50)
	except (ValueError, TypeError):
		raise frappe.ValidationError(_("Invalid audit journal page size.")) from None
	if not 1 <= limit <= 200:
		raise frappe.ValidationError(_("Invalid audit journal page size."))
	equality = {name: value_text(value) for name, value in filters.items() if name in _FILTER_FIELDS}
	for field in equality.keys() & ID_FILTERS.keys():
		if equality[field] is not None and not valid_correlation(field, equality[field]):
			raise frappe.ValidationError(_("Invalid audit context filter."))
	lower = _date_bound(filters.get("from_date"))
	upper = _date_bound(filters.get("to_date"), upper=True)
	return equality, lower, upper, limit


def _project(row):
	_, allowed = event_definition(row["kind"], replay=True)
	context = _stored_context(row["schema_version"], row.pop("investigation_context"))
	return {
		**row, "occurred_at": utc(row["occurred_at"]).isoformat(),
		"received_at": utc(row["received_at"]).isoformat(),
		"details": clean_details(json.loads(row["details"]), allowed),
		**({"context": context} if context is not None else {}),
	}


def read_page(stream, filters=None, cursor=None) -> JournalPage:
	check_stream(stream)
	equality, lower, upper, limit = _filters(filters)
	anchor = _decode_cursor(cursor)
	journal = DocType(JOURNALS[stream])
	intake = DocType(INTAKE)

	def select(table):
		query = frappe.qb.from_(table).select(
			table.name.as_("event_id"), *(table[field] for field in _PROJECTION_FIELDS),
		)
		for name, value in equality.items():
			if value is not None:
				query = query.where(table["name" if name == "event_id" else name] == _context_index(name, value))
		if lower:
			query = query.where(table.occurred_at >= lower[0])
		if upper:
			query = query.where(table.occurred_at <= upper[0] if upper[1] else table.occurred_at < upper[0])
		if anchor:
			query = query.where(
				(table.occurred_at < anchor[0]) | ((table.occurred_at == anchor[0]) & (table.name < anchor[1]))
			)
		return query

	pending = select(intake).where(intake.stream == stream).where(intake.status == "Pending")
	# A single read snapshot prevents the same event moving between sources mid-page.
	union = select(journal).union_all(pending)
	results = union.orderby("occurred_at", "event_id", order=Order.desc).limit(limit + 1).run(as_dict=True)
	rows = [_project(row) for row in results[:limit]]
	next_cursor = None
	if len(results) > limit:
		last = rows[-1]
		next_cursor = base64.urlsafe_b64encode(packed([last["occurred_at"], last["event_id"]]).encode()).decode()
	return {"rows": rows, "next_cursor": next_cursor}
