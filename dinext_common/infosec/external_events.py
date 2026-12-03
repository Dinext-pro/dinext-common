# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import json
import re

import frappe
from frappe import _

from dinext_common.infosec.access_events import selector
from dinext_common.infosec.events import SCHEMA_VERSION
from dinext_common.infosec.journal import get_event
from dinext_common.infosec.recorder import make_event, record_observation
from dinext_common.infosec.settings import get_external_source

_OUTPUT_KIND = {"output.printed", "output.written"}
_DELIVERY_IDENTITY = (
	"subject_type", "subject_id", "initiator_id", "effective_user_id", "target_kind", "target_id",
)
_FIELDS = {
	"source_id", "event_id", "kind", "outcome", "occurred_at", "operation_id", "actor",
	"target_type", "target_name", "details",
}
_EXTERNAL_ID = re.compile(r"[A-Za-z0-9_.:-]{1,120}")


def confirmation_fields(kind, delivery):
	if (kind not in _OUTPUT_KIND or not delivery or delivery.get("kind") != "output.delivered"
			or delivery.get("outcome") != "success" or str(delivery.get("source") or "").startswith("external.")):
		return None
	return {key: delivery.get(key) for key in ("actor", "target_type", "target_name", "session_id")}


def _confirmation_context(delivery):
	stored = delivery.get("context") if delivery.get("schema_version") == SCHEMA_VERSION else None
	return {"subject_type": "unknown", **{key: stored[key] for key in _DELIVERY_IDENTITY if stored and key in stored}}


def _payload(value):
	if isinstance(value, str):
		if len(value) > 16_384:
			_invalid()
		try:
			value = json.loads(value)
		except ValueError:
			_invalid()
	if not isinstance(value, dict) or value.keys() - _FIELDS:
		_invalid()
	if not all(isinstance(value.get(key), str) for key in ("source_id", "event_id", "kind", "outcome", "occurred_at")):
		_invalid()
	if not _EXTERNAL_ID.fullmatch(value["event_id"]):
		_invalid()
	if value["outcome"] not in {"success", "failure", "denied"}:
		_invalid()
	if not isinstance(value.get("details", {}), dict):
		_invalid()
	return value


def _invalid():
	frappe.throw(_("Invalid audit event."))


def _deny():
	frappe.throw(_("This source cannot submit the audit event."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def ingest_external_event(payload):
	data = _payload(payload)
	source = get_external_source(data["source_id"], user=frappe.session.user)
	kind, outcome = data["kind"], data["outcome"]
	if not source or kind not in (source.allowed_kinds or "").splitlines():
		_deny()

	details = dict(data.get("details", {}))
	event_key = data["event_id"]
	identity_context = None
	if kind in _OUTPUT_KIND:
		operation = data.get("operation_id")
		if not isinstance(operation, str) or not _EXTERNAL_ID.fullmatch(operation):
			_invalid()
		delivery = get_event(operation)
		origin = delivery.envelope() if delivery else None
		fields = confirmation_fields(kind, origin)
		if fields is None:
			frappe.throw(_("The output operation has no confirmed delivery."))
		identity_context = _confirmation_context(origin)
		details["operation_id"] = operation
		if outcome == "success":
			required = ("device",) if kind == "output.printed" else ("device", "directory", "filename")
			if any(not selector(details.get(key)) for key in required):
				_invalid()
		# Per source, each delivery has one confirmed terminal outcome for each physical action.
		event_key = f"{kind}:{operation}"
	else:
		if "operation_id" in data:
			_invalid()
		fields = {key: selector(data.get(key)) for key in ("actor", "target_type", "target_name")}

	try:
		event = make_event(
			kind, outcome, source=f"external.{source.source_id}",
			external_id=event_key, occurred_at=data["occurred_at"], workstation_id=source.workstation_id,
			details=details, context=identity_context, independent_identity=True, **fields,
		)
	except (TypeError, ValueError):
		_invalid()
	return {"event_id": record_observation(event, force=True)}
