import hashlib
import hmac
import json
import os
from socket import gethostname
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import frappe
from frappe import _

from dinext_common import __version__
from dinext_common.infosec import journal, settings
from dinext_common.infosec.events import (
	EVENT_ID,
	AuditConflict,
	AuditEvent,
	AuditUnavailable,
	clean_details,
	digest,
	event_definition,
	packed,
	utc,
	utc_now,
	validate,
	value_text,
)

__all__ = [
	"AuditConflict", "AuditUnavailable", "make_event", "record_change", "record_observation", "session_reference",
]


def session_reference(sid):
	"""Derive a correlation key that cannot be used to replay a session."""
	if not sid or sid == "Guest":
		return None
	key = frappe.conf.encryption_key or frappe.conf.db_password
	if not key:
		raise AuditUnavailable(_("Audit session correlation is unavailable."))
	return hmac.new(str(key).encode(), f"audit_session:{sid}".encode(), hashlib.sha256).hexdigest()


def _request_reference():
	if not getattr(frappe.local, "request", None):
		return None
	if not getattr(frappe.local, "information_security_request_id", None):
		frappe.local.information_security_request_id = uuid4().hex
	return frappe.local.information_security_request_id


def make_event(
	kind, outcome, *, actor=None, target_type=None, target_name=None, details=None, source="application",
	external_id=None, session_id=None, occurred_at=None, request_id=None, workstation_id=None,
):
	stream, fields = event_definition(kind)
	external_id = value_text(external_id)
	native_sid = getattr(getattr(frappe.local, "session", None), "sid", None)
	if not (isinstance(source, str) and source.startswith("external.")) and (session_id is None or session_id == native_sid):
		session_id = session_reference(native_sid)
	now = utc_now()
	site = getattr(frappe.local, "site", None)
	config = getattr(frappe.local, "conf", {})
	event = AuditEvent(
		event_id=digest([source, external_id]) if external_id else uuid4().hex,
		occurred_at=utc(occurred_at) if occurred_at is not None else now, received_at=now,
		actor=value_text(actor if actor is not None else settings.current_user(), required=True),
		kind=kind, outcome=outcome, stream=stream, source=source,
		target_type=value_text(target_type), target_name=value_text(target_name),
		details=clean_details(details if details is not None else {}, fields),
		external_id=external_id, session_id=value_text(session_id),
		request_id=value_text(request_id or _request_reference()),
		workstation_id=value_text(workstation_id), occurrence_supplied=occurred_at is not None,
		site=value_text(site),
		instance_id=value_text(config.get("information_security_instance_id") or site),
		node=value_text(gethostname()), app_version=value_text(__version__),
	)
	return validate(event)


def _spool_path():
	configured = getattr(frappe.conf, "information_security_spool_path", None)
	return Path(configured) if configured else Path(frappe.get_site_path("private", "audit-intake"))


def _fsync_directory(path):
	fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
	try:
		os.fsync(fd)
	finally:
		os.close(fd)


def _from_reserve(path):
	with path.open("r", encoding="utf-8") as content:
		data = json.load(content)
	event = validate(
		AuditEvent(**(data | {
			"occurred_at": utc(data["occurred_at"]), "received_at": utc(data["received_at"]),
		})), replay=True
	)
	if path.name != event.event_id + ".json":
		raise AuditUnavailable(_("An audit reserve entry has an invalid identifier."))
	return event


def reserve_event(event_id):
	if not isinstance(event_id, str) or not EVENT_ID.fullmatch(event_id):
		return None
	try:
		return _from_reserve(_spool_path() / (event_id + ".json"))
	except FileNotFoundError:
		return None


def _prior_reserve_event(event):
	try:
		prior = reserve_event(event.event_id)
	except OSError:
		return None
	if prior and prior.fingerprint != event.fingerprint:
		raise AuditConflict(_("Conflicting audit event identifier."))
	return prior


def _write_reserve(event):
	path = _spool_path()
	try:
		path.mkdir(mode=0o700)
	except FileExistsError:
		pass
	else:
		_fsync_directory(path.parent)
	destination = path / (event.event_id + ".json")
	with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path, prefix=".audit-", delete=False) as stage:
		temporary = Path(stage.name)
		try:
			stage.write(packed(event.envelope()))
			stage.flush()
			os.fsync(stage.fileno())
			try:
				os.link(temporary, destination)
			except FileExistsError:
				prior = _from_reserve(destination)
				if prior.fingerprint != event.fingerprint:
					raise AuditConflict(_("Conflicting audit event identifier.")) from None
			_fsync_directory(path)
		finally:
			temporary.unlink(missing_ok=True)


def _write_independently(event):
	with journal.independent_transaction():
		return journal.accept(event)


def record_change(event, *, force=False):
	"""Accept a mutation within the transaction owned by its caller."""
	if not force and not settings.is_enabled():
		return None
	validate(event, replay=True)
	if _prior_reserve_event(event):
		raise AuditConflict(_("The audit identifier already belongs to an observation."))
	try:
		return journal.accept(event)
	except AuditConflict:
		raise
	except Exception as error:
		raise AuditUnavailable(_("Audit storage is unavailable.")) from error


def record_observation(event, *, force=False):
	"""Accept an observation independently of the work it describes."""
	if not force and not settings.is_enabled():
		return None
	validate(event, replay=True)
	prior = _prior_reserve_event(event)
	if prior:
		event = prior
	try:
		_write_independently(event)
	except AuditConflict:
		raise
	except Exception:
		try:
			_write_reserve(event)
		except AuditConflict:
			raise
		except Exception as error:
			raise AuditUnavailable(_("Audit storage and reserve are unavailable.")) from error
	return event.event_id


def replay_reserve(*, limit=250):
	path = _spool_path()
	count = 0
	for entry in sorted(path.glob("*.json"))[:limit]:
		try:
			event = _from_reserve(entry)
		except FileNotFoundError:
			continue
		try:
			_write_independently(event)
		except AuditConflict:
			frappe.logger("information_security").error("Audit reserve identifier conflict")
			continue
		entry.unlink(missing_ok=True)
		count += 1
	if count:
		_fsync_directory(path)
	return count
