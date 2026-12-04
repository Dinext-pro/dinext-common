import base64
import json
from contextlib import contextmanager, suppress
from datetime import timedelta
from typing import TypedDict

import frappe
from frappe import _
from frappe.database import get_db
from frappe.query_builder import Case, DocType, Order

from dinext_common.infosec.context import ID_FILTERS, valid_correlation
from dinext_common.infosec.events import (
	ADMINISTRATIVE,
	APPLICATION,
	EVENT_ID,
	STREAMS,
	AuditConflict,
	AuditEvent,
	AuditUnavailable,
	digest,
	packed,
	retry_evidence,
	utc,
	utc_now,
	validate,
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
_PUBLIC_FIELDS = (
	"actor", "kind", "outcome", "target_type", "target_name", "source", "session_id", "request_id",
	"site", "instance_id", "node", "app_version", "schema_version", "workstation_id",
)


class CorruptAuditRow(frappe.ValidationError):
	pass


class _JournalRows(TypedDict):
	rows: list[dict]
	next_cursor: str | None


class JournalPage(_JournalRows, total=False):
	skipped_invalid: int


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
	values["investigation_context"] = packed(event.context)
	values.update({field: _context_index(field, event.context.get(field)) for field in ID_FILTERS})
	return {field: values[field] for field in _EVENT_FIELDS}


def _context_index(field, value):
	# An encoded gateway ID retains exact matching on case-insensitive databases.
	return digest(value) if field == "gateway_request_id" and value else value


def _stored_json(value):
	decoded = json.loads(value)
	if value != packed(decoded):
		raise ValueError
	return decoded


def accept(event, *, retry=None):
	validate(event, replay=True)
	evidence = event.retry_identity if event.external_id else {}
	if retry is not None:
		evidence = retry_evidence(retry, event.fingerprint, evidence)
	row = _event_values(event) | {
		"stream": event.stream, "fingerprint": event.fingerprint, "status": "Pending",
		"accepted_at": _db_time(utc_now()), "retry_identity": packed(evidence) if evidence else None,
	}
	if not insert_row(INTAKE, event.event_id, row, once=True):
		prior = frappe.db.get_value(INTAKE, event.event_id, ["fingerprint", "retry_identity"],
			as_dict=True, for_update=True)
		try:
			known = _stored_json(prior.retry_identity) if prior.retry_identity else {}
			if not isinstance(known, dict):
				raise ValueError
		except (ValueError, TypeError, RecursionError):
			raise AuditConflict(_("Conflicting audit event identifier.")) from None
		merged = retry_evidence(event, prior.fingerprint, known)
		if retry is not None:
			merged = retry_evidence(retry, prior.fingerprint, merged)
		if merged != known:
			frappe.db.set_value(INTAKE, event.event_id, "retry_identity", packed(merged), update_modified=False)
	return event.event_id


def _row_event(row, stream):
	try:
		fields = {field: row[field] for field in _EVENT_FIELDS if field not in ("details", *_CONTEXT_COLUMNS)}
		occurred_at, received_at = utc(fields["occurred_at"]), utc(fields["received_at"])
		supplied = fields["occurrence_supplied"]
		if type(supplied) not in (int, bool) or supplied not in (0, 1):
			raise ValueError
		return validate(AuditEvent(
			**(fields | {"occurred_at": occurred_at, "received_at": received_at, "occurrence_supplied": bool(supplied)}),
			event_id=row["name"], stream=stream, details=_stored_json(row["details"]),
			context=_stored_json(row["investigation_context"]),
		), replay=True)
	except (ValueError, TypeError, KeyError, RecursionError, frappe.ValidationError):
		raise CorruptAuditRow(_("Invalid audit record.")) from None


def _database_event(event_id):
	with independent_transaction():
		row = frappe.db.get_value(
			INTAKE, event_id, ["status", "stream", *_EVENT_FIELDS], as_dict=True,
		)
		if row and row["status"] in ("Pending", "Published", "Quarantined"):
			if row["status"] == "Pending":
				return _row_event(row | {"name": event_id}, row["stream"])
			if row["status"] == "Published" and (doctype := JOURNALS.get(row["stream"])):
				stored = frappe.db.get_value(doctype, event_id, list(_EVENT_FIELDS), as_dict=True)
				if stored:
					return _row_event(stored | {"name": event_id}, row["stream"])
			raise CorruptAuditRow(_("Invalid audit record."))
	return None


def get_event(event_id):
	from dinext_common.infosec.recorder import reserve_event

	if not isinstance(event_id, str) or not EVENT_ID.fullmatch(event_id):
		return None
	database_error = None
	try:
		event = _database_event(event_id)
	except CorruptAuditRow:
		raise AuditUnavailable(_("Audit storage is unavailable.")) from None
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


def _quarantine(event_id, status):
	table = DocType(INTAKE)
	(
		frappe.qb.update(table).set(table.status, "Quarantined")
		.where(table.name == event_id).where(table.status == status).run()
	)


def _collection_batch(limit, seen):
	table = DocType(INTAKE)
	candidates = (
		frappe.qb.from_(table).select(table.name, table.status, table.stream, table.accepted_at,
			*(table[field] for field in _EVENT_FIELDS))
		.where(table.collected_at.isnull()).orderby(table.accepted_at, table.name).limit(limit)
	)
	if seen:
		candidates = candidates.where(table.name.notin(sorted(seen)))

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
	return queue, published


def pending_collection(limit):
	"""Read both delivery states before contacting the receiver."""
	events = []
	seen = set()
	with independent_transaction():
		# Refill once only when confirmed corruption occupied part of a full batch.
		for _attempt in range(2):
			remaining = limit - len(events)
			queue, published = _collection_batch(remaining, seen)
			for candidate in queue:
				seen.add(candidate.name)
				row = candidate if candidate.status == "Pending" else published.get(candidate.name)
				try:
					if row is None:
						raise CorruptAuditRow(_("Invalid audit record."))
					event = _row_event(row, candidate.stream)
				except CorruptAuditRow:
					_quarantine(candidate.name, candidate.status)
				else:
					events.append(event)
			if len(events) == limit or len(queue) < remaining:
				break
	return events


def mark_collected(event_ids):
	if not event_ids:
		return
	table = DocType(INTAKE)
	with independent_transaction():
		(
			frappe.qb.update(table).set(table.collected_at, _db_time(utc_now()))
			.where(table.name.isin(event_ids)).where(table.collected_at.isnull())
			.where(table.status.isin(("Pending", "Published"))).run()
		)


def open_generation(stream, number, *, now=None):
	name = f"{stream}-{number:020d}"
	insert_row(GENERATION, name, {
		"stream": stream, "generation_number": number, "status": "Open", "event_count": 0,
		"opened_at": _db_time(now or utc_now()),
	}, once=True)
	return name


def ensure_storage():
	from dinext_common.infosec.role_conflicts import ensure_membership_lock

	frappe.db.add_index(INTAKE, ["collected_at", "status", "accepted_at", "name"], "audit_intake_collector_index")
	frappe.db.add_index(INTAKE, ["stream", "status", "occurred_at"], "audit_intake_publication_index")
	frappe.db.add_index(JOURNALS[APPLICATION], ["kind", "occurred_at"], "application_audit_metric_index")
	for stream in STREAMS:
		name = open_generation(stream, 1)
		insert_row(STATE, stream, {"generation": name}, once=True)
	insert_row(STATE, "integrity", {}, once=True)
	ensure_membership_lock()


def generation_state(stream, *, lock=False):
	check_stream(stream)
	name = frappe.db.get_value(STATE, stream, "generation", for_update=lock)
	if not name:
		raise AuditUnavailable(_("Audit storage is unavailable."))
	return frappe.db.get_value(GENERATION, name, "*", as_dict=True, for_update=lock)


def publish(event, generation, sequence):
	validate(event, replay=True)
	_publish(event, generation, sequence)


def _publish(event, generation, sequence):
	from dinext_common.infosec.privacy_events import is_disclosure

	row = _event_values(event) | {
		"generation": generation, "event_sequence": sequence,
	}
	if is_disclosure(event):
		row["privacy_disclosure"] = 1
		if resources := event.details.get("resources"):
			row["privacy_export_resources"] = "|" + "|".join(resources) + "|"
	insert_row(JOURNALS[event.stream], event.event_id, row)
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
	if batch <= 0:
		return 0
	table = DocType(INTAKE)
	pending = (
		frappe.qb.from_(table).select(table.name, *(table[field] for field in _EVENT_FIELDS))
		.where(table.stream == stream).where(table.status == "Pending")
		.orderby(table.accepted_at, table.name).for_update()
	)
	last = generation["last_occurred_at"]
	published = 0
	for _attempt in range(2):
		remaining = batch - published
		rows = pending.limit(remaining).run(as_dict=True)
		for row in rows:
			try:
				event = _row_event(row, stream)
			except CorruptAuditRow:
				_quarantine(row["name"], "Pending")
				continue
			published += 1
			_publish(event, generation["name"], count + published)
			retention_time = max(row["occurred_at"], row["received_at"])
			if last is None or retention_time > last:
				last = retention_time
		if published == batch or len(rows) < remaining:
			break
	if published:
		frappe.db.set_value(GENERATION, generation["name"], {
			"event_count": count + published, "last_occurred_at": last,
		}, update_modified=False)
	return published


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
		if not isinstance(cursor, str) or len(cursor) > 1280:
			raise ValueError
		value = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
		if not isinstance(value, list) or len(value) != 2 or not isinstance(value[1], str):
			raise ValueError
		if not 0 < len(value[1]) <= 140:
			raise ValueError
		return (_db_time(value[0]) if value[0] is not None else None), value[1]
	except (ValueError, TypeError, frappe.ValidationError):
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


def _project(event, generation):
	return {field: getattr(event, field) for field in _PUBLIC_FIELDS} | {
		"event_id": event.event_id, "generation": generation, "occurred_at": event.occurred_at.isoformat(),
		"received_at": event.received_at.isoformat(), "details": event.details, "context": event.context,
	}


def read_page(stream, filters=None, cursor=None) -> JournalPage:
	check_stream(stream)
	equality, lower, upper, limit = _filters(filters)
	anchor = _decode_cursor(cursor)
	journal = DocType(JOURNALS[stream])
	intake = DocType(INTAKE)

	def select(table):
		query = frappe.qb.from_(table).select(
			table.name, table.generation, *(table[field] for field in _EVENT_FIELDS),
			Case().when(table.occurred_at.isnull(), 1).else_(0).as_("missing_timestamp"),
		)
		for name, value in equality.items():
			if value is not None:
				query = query.where(table["name" if name == "event_id" else name] == _context_index(name, value))
		if lower:
			query = query.where(table.occurred_at >= lower[0])
		if upper:
			query = query.where(table.occurred_at <= upper[0] if upper[1] else table.occurred_at < upper[0])
		if anchor:
			at, name = anchor
			if at is None:
				query = query.where(table.occurred_at.isnull() & (table.name < name))
			else:
				query = query.where(table.occurred_at.isnull() | (table.occurred_at < at)
					| ((table.occurred_at == at) & (table.name < name)))
		return query

	pending = select(intake).where(intake.stream == stream).where(
		(intake.status == "Pending") | ((intake.status == "Quarantined") & intake.generation.isnull())
	)
	# One snapshot prevents duplicates when events move from intake to the journal.
	union = select(journal).union_all(pending)
	results = (
		union.orderby("missing_timestamp").orderby("occurred_at", "name", order=Order.desc)
		.limit(limit + 1).run(as_dict=True)
	)
	rows = []
	skipped = 0
	for row in results[:limit]:
		try:
			event = _row_event(row, stream)
		except CorruptAuditRow:
			skipped += 1
		else:
			rows.append(_project(event, row["generation"]))
	next_cursor = None
	if len(results) > limit:
		last = results[limit - 1]
		at = utc(last["occurred_at"]).isoformat() if last["occurred_at"] is not None else None
		next_cursor = base64.urlsafe_b64encode(packed([at, last["name"]]).encode()).decode()
	page = {"rows": rows, "next_cursor": next_cursor}
	if skipped:
		page["skipped_invalid"] = skipped
	return page
