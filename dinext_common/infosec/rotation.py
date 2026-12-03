from dataclasses import replace
from datetime import timedelta
from typing import TypedDict

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import cint

from dinext_common.infosec import journal, settings
from dinext_common.infosec.events import LEGACY_SCHEMA_VERSION, SCHEMA_VERSION, STREAMS, digest, utc, utc_now, value_text
from dinext_common.infosec.recorder import make_event, record_change, replay_reserve


class RotationStatus(TypedDict):
	stream: str
	generation: str
	status: str
	event_count: int
	archived_generation: str | None
	digest: str | None
	receipt: str | None


def status(stream, *, lock=False) -> RotationStatus:
	generation = journal.generation_state(stream, lock=lock)
	state = frappe.db.get_value(journal.STATE, stream, "status", for_update=lock)
	previous_number = generation["generation_number"] - 1
	previous = (
		frappe.db.get_value(
			journal.GENERATION, f"{stream}-{previous_number:020d}",
			["name", "digest", "archive_receipt"], as_dict=True, for_update=lock,
		) if previous_number else None
	)
	return {
		"stream": stream, "generation": generation["name"],
		"status": state or generation["status"].lower(), "event_count": generation["event_count"],
		"archived_generation": previous["name"] if previous else None,
		"digest": previous["digest"] if previous else None,
		"receipt": previous["archive_receipt"] if previous else None,
	}


def seal_generation(
	stream, actor, reason, adapter, *, expected_generation=None, replace_adapter=False,
) -> RotationStatus:
	generation = journal.generation_state(stream, lock=True)
	if expected_generation not in {None, generation["name"]}:
		return status(stream, lock=True)
	if generation["status"] == "Open":
		frappe.db.set_value(journal.GENERATION, generation["name"], {
			"status": "Sealed", "sealed_at": journal._db_time(utc_now()),
			"archive_adapter": adapter, "reason": reason, "originator": actor,
		}, update_modified=False)
		frappe.db.set_value(journal.STATE, stream, "status", "sealed", update_modified=False)
	elif replace_adapter and generation["status"] == "Sealed" and generation["archive_adapter"] != adapter:
		try:
			available = callable(settings.adapter("archive", adapter))
		except (ImportError, AttributeError):
			available = False
		if not available:
			raise frappe.ValidationError(_("The audit adapter is unavailable or ambiguous."))
		frappe.db.set_value(journal.GENERATION, generation["name"], {
			"archive_adapter": adapter, "archive_revision": cint(generation["archive_revision"]) + 1,
		}, update_modified=False)
		frappe.db.set_value(journal.STATE, stream, {"status": "sealed", "checked_at": None}, update_modified=False)
	return status(stream, lock=True)


def _rotation_event(generation, outcome, phase):
	event = make_event(
		"journal.rotate", outcome, actor=generation["originator"], source="maintenance",
		target_type=journal.JOURNALS[generation["stream"]], target_name=generation["name"],
		details={
			"operation": "rotation", "stream": generation["stream"], "reason": generation["reason"],
			"phase": phase, "generation": generation["name"], "archive_adapter": generation["archive_adapter"],
		},
	)
	record_change(event, force=True)


def _records(generation):
	stream = generation["stream"]
	table = DocType(journal.JOURNALS[stream])
	rows = (
		frappe.qb.from_(table).select(table.name, table.event_sequence, *(table[field] for field in journal._EVENT_FIELDS))
		.where(table.generation == generation["name"]).orderby(table.event_sequence).run(as_dict=True)
	)
	return [
		{
			**journal._row_event(row, stream).envelope(),
			"generation": generation["name"], "event_sequence": row["event_sequence"],
		}
		for row in rows
	]


def _manifest(generation, records):
	return {
		"generation": generation["name"], "stream": generation["stream"],
		"site": frappe.local.site, "sealed_at": utc(generation["sealed_at"]).isoformat(),
		"actor": generation["originator"], "reason": generation["reason"],
		"count": len(records), "digest": digest(records),
	}


def _verified_receipt(manifest, acknowledgment):
	if (
		not isinstance(acknowledgment, dict)
		or type(acknowledgment.get("count")) is not int
		or acknowledgment["count"] != manifest["count"]
		or acknowledgment.get("digest") != manifest["digest"]
	):
		return None
	try:
		return value_text(acknowledgment.get("receipt"), required=True)
	except frappe.ValidationError:
		return None


def _is_current_attempt(current, generation):
	return (
		current["status"] == "Sealed"
		and current["name"] == generation["name"]
		and current["archive_adapter"] == generation["archive_adapter"]
		and current["archive_revision"] == generation["archive_revision"]
	)


def _confirm_archive(generation, manifest, receipt):
	stream = generation["stream"]
	with journal.independent_transaction():
		current = journal.generation_state(stream, lock=True)
		if not _is_current_attempt(current, generation):
			return False
		at = utc_now()
		frappe.db.set_value(journal.GENERATION, generation["name"], {
			"status": "Archived", "digest": manifest["digest"], "archive_receipt": receipt,
			"archived_at": journal._db_time(at),
		}, update_modified=False)
		successor = journal.open_generation(stream, current["generation_number"] + 1, now=at)
		event = replace(make_event(
			"journal.rotation", "success", actor=generation["originator"], source="maintenance",
			target_type=journal.JOURNALS[stream], target_name=successor,
			external_id=generation["name"], occurred_at=at,
			details={
				"stream": stream, "previous_generation": generation["name"], "generation": successor,
				"count": manifest["count"], "digest": manifest["digest"], "archive_receipt": receipt,
				"sealed_at": manifest["sealed_at"], "reason": generation["reason"],
			},
		), stream=stream)
		journal.accept(event)
		journal.publish(event, successor, 1)
		frappe.db.set_value(journal.GENERATION, successor, {
			"event_count": 1, "last_occurred_at": journal._db_time(at),
		}, update_modified=False)
		frappe.db.set_value(journal.STATE, stream, {
			"generation": successor, "status": None, "checked_at": journal._db_time(at),
		}, update_modified=False)
		_rotation_event(generation, "success", "archive_confirmed")
	return True


def _archive_failed(generation, phase):
	stream = generation["stream"]
	with journal.independent_transaction():
		current = journal.generation_state(stream, lock=True)
		if not _is_current_attempt(current, generation):
			return
		state = frappe.db.get_value(journal.STATE, stream, "status")
		if state != phase:
			_rotation_event(generation, "failure", phase)
		frappe.db.set_value(journal.STATE, stream, {
			"status": phase, "checked_at": journal._db_time(utc_now()),
		}, update_modified=False)


def _archive(stream):
	with journal.independent_transaction():
		generation = journal.generation_state(stream)
		if generation["status"] != "Sealed":
			return False
		records = _records(generation)
		if len(records) != generation["event_count"]:
			manifest = None
		else:
			manifest = _manifest(generation, records)
	if manifest is None:
		_archive_failed(generation, "archive_count_mismatch")
		return False
	try:
		archive = settings.adapter("archive", generation["archive_adapter"])
		if not callable(archive):
			raise TypeError("Archive adapter is not callable")
		receipt = _verified_receipt(manifest, archive(manifest.copy(), records))
	except Exception:
		_archive_failed(generation, "archive_unavailable")
		return False
	if receipt is None:
		_archive_failed(generation, "archive_unconfirmed")
		return False
	return _confirm_archive(generation, manifest, receipt)


def collect(adapter_name, *, limit=250):
	"""Replay collector delivery from local records and verify each acknowledgment."""
	if not adapter_name:
		return 0
	handler = settings.adapter("collector", adapter_name)
	configured = (getattr(frappe.local, "conf", {}) or {}).get("information_security_collector_schema_version")
	version = SCHEMA_VERSION if str(configured) == str(SCHEMA_VERSION) else LEGACY_SCHEMA_VERSION
	table = DocType(journal.INTAKE)
	with journal.independent_transaction():
		ids = (
			frappe.qb.from_(table).select(table.name).where(table.status != "Expired")
			.where(table.collected_at.isnull()).orderby(table.accepted_at, table.name).limit(limit).run(pluck=True)
		)
	delivered = 0
	for event_id in ids:
		event = journal.get_event(event_id)
		if event is None:
			continue
		try:
			acknowledgment = handler(event.envelope(version=version))
		except Exception:
			break
		if not isinstance(acknowledgment, dict) or acknowledgment.get("event_id") != event_id:
			break
		with journal.independent_transaction():
			frappe.db.set_value(journal.INTAKE, event_id, "collected_at", journal._db_time(utc_now()),
				update_modified=False)
		delivered += 1
	return delivered


def integrity_status():
	row = frappe.db.get_value(journal.STATE, "integrity", ["status", "checked_at"], as_dict=True)
	if not row or not row["checked_at"]:
		return {"status": "pending", "checked_at": None}
	return {"status": row["status"], "checked_at": utc(row["checked_at"]).isoformat()}


def _integrity_policy(policy):
	return (policy.integrity_adapter, policy.integrity_interval_minutes, policy.integrity_components)


def check_integrity(policy, *, now=None):
	if not policy.integrity_adapter:
		return False
	now = now or utc_now()
	with journal.independent_transaction():
		latest = integrity_status()["checked_at"]
		if latest and now < utc(latest) + timedelta(minutes=policy.integrity_interval_minutes):
			return False
	components = tuple(settings.split_values(policy.integrity_components))
	failed = components
	try:
		verifier = settings.adapter("integrity", policy.integrity_adapter)
		results = verifier(components)
		if isinstance(results, dict) and results.keys() == set(components):
			failed = tuple(component for component in components if results[component] is not True)
	except Exception:
		pass
	with journal.independent_transaction():
		frappe.db.get_value(journal.STATE, "integrity", "name", for_update=True)
		if _integrity_policy(settings.get_settings()) != _integrity_policy(policy):
			return False
		latest = integrity_status()["checked_at"]
		if latest and now < utc(latest) + timedelta(minutes=policy.integrity_interval_minutes):
			return False
		outcome = "failure" if failed else "success"
		record_change(make_event(
			"integrity.check", outcome, actor="System", source="maintenance", target_type=settings.SETTINGS,
			details={
				"operation": "verify", "phase": outcome, "count": len(components),
				"components": list(failed or components),
			},
		), force=True)
		frappe.db.set_value(journal.STATE, "integrity", {
			"status": outcome, "checked_at": journal._db_time(now),
		}, update_modified=False)
	return True


def purge_retained_generations(retention_days, *, collector_required=False, now=None, limit=50):
	"""Remove acknowledged local generations whose last recorded time precedes the cutoff."""
	cutoff = journal._db_time((now or utc_now()) - timedelta(days=retention_days))
	table = DocType(journal.GENERATION)
	intake = DocType(journal.INTAKE)
	count = 0
	with journal.independent_transaction():
		candidates = (
			frappe.qb.from_(table).select(table.name, table.stream).where(table.status == "Archived")
			.where((table.last_occurred_at < cutoff) | (table.last_occurred_at.isnull() & (table.sealed_at < cutoff)))
			.orderby(table.sealed_at).limit(limit).run(as_dict=True)
		)
		for row in candidates:
			current = frappe.db.get_value(journal.GENERATION, row["name"], "status", for_update=True, skip_locked=True)
			if current != "Archived":
				continue
			if collector_required and (
				frappe.qb.from_(intake).select(intake.name).where(intake.generation == row["name"])
				.where(intake.collected_at.isnull()).limit(1).run()
			):
				continue
			frappe.db.delete(journal.JOURNALS[row["stream"]], {"generation": row["name"]})
			frappe.db.set_value(journal.INTAKE, {"generation": row["name"]}, "status", "Expired", update_modified=False)
			frappe.db.set_value(journal.GENERATION, row["name"], "status", "Expired", update_modified=False)
			count += 1
	return count


def _maintain_stream(stream, policy, now):
	archive_adapter = policy.archive_adapter
	capacity = policy.generation_max_events or settings.DEFAULT_GENERATION_MAX_EVENTS
	with journal.independent_transaction():
		journal.drain(stream, capacity=capacity)
		generation = journal.generation_state(stream, lock=True)
		if generation["status"] == "Open" and generation["event_count"] and (
			generation["event_count"] >= capacity
			or utc(generation["opened_at"]) < now - timedelta(days=policy.retention_days or settings.DEFAULT_RETENTION_DAYS)
		):
			if archive_adapter:
				reason = "capacity" if generation["event_count"] >= capacity else "retention"
				seal_generation(stream, "System", reason, archive_adapter, expected_generation=generation["name"])
			else:
				frappe.db.set_value(journal.STATE, stream, "status", "archive_unconfigured", update_modified=False)
	if _archive(stream):
		with journal.independent_transaction():
			journal.drain(stream, capacity=capacity)


def _purge_snapshots(days, now):
	from dinext_common.infosec.deletion import expire_snapshots

	if not 1 <= days <= 36500:
		return
	with journal.independent_transaction():
		# Frappe saves Single settings by replacing their stored rows.
		current = frappe.db.get_singles_dict(settings.SETTINGS, for_update=True)
		if current.get("snapshot_retention_days") == str(days):
			expire_snapshots(journal._db_time(now - timedelta(days=days)))


def maintain_audit():
	"""Open a separate transaction for each recovery and maintenance operation."""
	policy = settings.get_settings()
	now = utc_now()
	days = policy.retention_days or settings.DEFAULT_RETENTION_DAYS
	snapshot_days = cint(policy.get("snapshot_retention_days"))
	tasks = (
		replay_reserve,
		*(_stream_task(stream, policy, now) for stream in STREAMS),
		lambda: collect(policy.collector_adapter),
		lambda: check_integrity(policy, now=now),
		lambda: purge_retained_generations(days, collector_required=bool(policy.collector_adapter), now=now),
		lambda: _purge_snapshots(snapshot_days, now),
	)
	for task in tasks:
		try:
			task()
		except Exception:
			frappe.logger("information_security").error("An audit maintenance operation failed")


def _stream_task(stream, policy, now):
	return lambda: _maintain_stream(stream, policy, now)
