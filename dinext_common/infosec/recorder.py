import hashlib
import hmac
import json
import os
from pathlib import Path
from socket import gethostname
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from uuid import uuid4

import frappe
from frappe import _

from dinext_common import __version__
from dinext_common.infosec import journal, settings
from dinext_common.infosec.context import result_fields
from dinext_common.infosec.events import (
	EVENT_ID,
	SCHEMA_VERSION,
	AuditConflict,
	AuditEvent,
	AuditUnavailable,
	clean_details,
	digest,
	event_definition,
	packed,
	retry_evidence,
	utc,
	utc_now,
	validate,
	value_text,
)
from dinext_common.infosec.request_context import current_request_context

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
	context=None, target_kind=None, target_creation=None, response_status=None, independent_identity=False,
):
	stream, fields = event_definition(kind)
	external_id = value_text(external_id)
	native_sid = getattr(getattr(frappe.local, "session", None), "sid", None)
	external = isinstance(source, str) and source.startswith("external.")
	if not external and (session_id is None or session_id == native_sid):
		session_id = session_reference(native_sid)
	now = utc_now()
	site = getattr(frappe.local, "site", None)
	config = getattr(frappe.local, "conf", {})
	explicit_actor = actor
	actor = value_text(actor if actor is not None else settings.current_user(), required=True)
	target_type = value_text(target_type)
	target_name = value_text(target_name)
	from dinext_common.infosec.identity import event_context

	investigation = event_context(
		kind, outcome, actor=explicit_actor if external else actor,
		target_type=target_type, target_name=target_name, source=source,
		target_kind=target_kind, target_creation=target_creation, independent=independent_identity,
	)
	investigation.update(current_request_context())
	investigation.update(result_fields(outcome, response_status))
	if context is not None:
		investigation.update(context)
	event = AuditEvent(
		event_id=digest([source, external_id]) if external_id else uuid4().hex,
		occurred_at=utc(occurred_at) if occurred_at is not None else now, received_at=now,
		actor=actor,
		kind=kind, outcome=outcome, stream=stream, source=source,
		target_type=target_type, target_name=target_name,
		details=clean_details(details if details is not None else {}, fields),
		external_id=external_id, session_id=value_text(session_id),
		request_id=value_text(request_id or _request_reference()),
		workstation_id=value_text(workstation_id), occurrence_supplied=occurred_at is not None,
		site=value_text(site),
		instance_id=value_text(config.get("information_security_instance_id") or site),
		node=value_text(gethostname()), app_version=value_text(__version__),
		schema_version=SCHEMA_VERSION, context=investigation,
	)
	return validate(event)


def _configured_spool_path():
	config = getattr(frappe.local, "conf", None)
	configured = getattr(config, "information_security_spool_path", None)
	return Path(configured) if configured else None


def _spool_path():
	configured = _configured_spool_path()
	if configured is None:
		return Path(frappe.get_site_path("private", "audit-intake"))
	site = getattr(frappe.local, "site", None)
	if not site:
		raise AuditUnavailable(_("Audit storage is unavailable."))
	return configured / f"site-{hashlib.sha256(site.encode()).hexdigest()}"


def _fsync_directory(path):
	fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
	try:
		os.fsync(fd)
	finally:
		os.close(fd)


def _from_reserve(path, site):
	if not S_ISREG(path.lstat().st_mode):
		raise AuditUnavailable(_("Audit storage is unavailable."))
	try:
		with path.open("r", encoding="utf-8") as content:
			data = json.load(content)
		if not isinstance(data, dict):
			raise ValueError
		if not site or data.get("site") != site:
			raise ValueError
		event = validate(
			AuditEvent(**(data | {
				"occurred_at": utc(data["occurred_at"]), "received_at": utc(data["received_at"]),
			})), replay=True
		)
		if path.name == event.event_id + ".json":
			return event
	except (KeyError, RecursionError, TypeError, ValueError, frappe.ValidationError):
		pass
	raise AuditUnavailable(_("Audit storage is unavailable.")) from None


def reserve_event(event_id):
	if not isinstance(event_id, str) or not EVENT_ID.fullmatch(event_id):
		return None
	site = getattr(frappe.local, "site", None)
	try:
		return _from_reserve(_spool_path() / (event_id + ".json"), site)
	except FileNotFoundError:
		return None


def _prior_reserve_event(event):
	try:
		prior = reserve_event(event.event_id)
	except OSError:
		return None
	if prior:
		retry_evidence(event, prior.fingerprint, prior.retry_identity if prior.external_id else {})
	return prior


def _write_reserve(event):
	site = getattr(frappe.local, "site", None)
	if event.site != site:
		raise AuditUnavailable(_("Audit storage is unavailable."))
	path = _spool_path()
	configured = _configured_spool_path()
	if configured is not None:
		configured.mkdir(mode=0o700, exist_ok=True)
	path.mkdir(mode=0o700, exist_ok=True)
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
				prior = _from_reserve(destination, site)
				known = prior.retry_identity if prior.external_id else {}
				if retry_evidence(event, prior.fingerprint, known) != known:
					raise AuditUnavailable(_("Audit storage is unavailable.")) from None
		finally:
			temporary.unlink(missing_ok=True)
	_fsync_directory(path)
	_fsync_directory(path.parent)
	if configured is not None:
		_fsync_directory(configured.parent)


def _write_independently(event, *, retry=None):
	with journal.independent_transaction():
		return journal.accept(event, retry=retry)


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
	retry = {}
	if prior and event.external_id and event.retry_identity.keys() - prior.retry_identity.keys():
		retry["retry"] = event
	if prior:
		event = prior
	try:
		_write_independently(event, **retry)
	except AuditConflict:
		raise
	except Exception as error:
		if retry:
			raise AuditUnavailable(_("Audit storage is unavailable.")) from error
		try:
			_write_reserve(event)
		except AuditConflict:
			raise
		except Exception as error:
			raise AuditUnavailable(_("Audit storage and reserve are unavailable.")) from error
	return event.event_id


def replay_reserve(*, limit=250):
	if limit <= 0:
		return 0
	site = getattr(frappe.local, "site", None)
	recovered = 0
	path = _spool_path()
	cleaned = False
	try:
		for entry in sorted(path.glob("*.json")):
			try:
				event = _from_reserve(entry, site)
			except FileNotFoundError:
				continue
			except (AuditUnavailable, OSError):
				frappe.logger("information_security").error("An audit reserve entry could not be read")
				continue
			try:
				_write_independently(event)
			except AuditConflict:
				frappe.logger("information_security").error("Audit reserve identifier conflict")
				continue
			try:
				entry.unlink(missing_ok=True)
			except OSError:
				frappe.logger("information_security").error("An audit reserve entry could not be removed")
				continue
			cleaned = True
			recovered += 1
			if recovered >= limit:
				return recovered
	finally:
		if cleaned:
			_fsync_directory(path)
	return recovered
