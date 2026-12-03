# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import json
import re

import frappe
from frappe import _

from dinext_common.infosec.access_events import selector
from dinext_common.infosec.journal import get_event
from dinext_common.infosec.recorder import AuditUnavailable, make_event, record_observation
from dinext_common.infosec.settings import get_external_source, is_enabled

_OUTPUT_KIND = {"output.printed", "output.written"}
_FIELDS = {
	"source_id", "event_id", "kind", "outcome", "occurred_at", "operation_id", "actor",
	"target_type", "target_name", "details",
}
_EXTERNAL_ID = re.compile(r"[A-Za-z0-9_.:-]{1,120}")


def confirmation_fields(kind, delivery):
	if (kind not in _OUTPUT_KIND or not delivery or delivery.get("kind") != "output.delivered"
			or delivery.get("outcome") != "success"):
		return None
	return {key: delivery.get(key) for key in ("actor", "target_type", "target_name", "session_id")}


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
	if not is_enabled():
		_deny()
	source = get_external_source(data["source_id"], user=frappe.session.user)
	kind, outcome = data["kind"], data["outcome"]
	if not source or kind not in (source.allowed_kinds or "").splitlines():
		_deny()

	details = dict(data.get("details", {}))
	event_key = data["event_id"]
	if kind in _OUTPUT_KIND:
		operation = data.get("operation_id")
		if not isinstance(operation, str) or not _EXTERNAL_ID.fullmatch(operation):
			_invalid()
		delivery = get_event(operation)
		context = confirmation_fields(kind, delivery.envelope() if delivery else None)
		if context is None:
			frappe.throw(_("The output operation has no confirmed delivery."))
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
		context = {key: selector(data.get(key)) for key in ("actor", "target_type", "target_name")}

	try:
		event = make_event(
			kind, outcome, source=f"external.{source.source_id}",
			external_id=event_key, occurred_at=data["occurred_at"], workstation_id=source.workstation_id,
			details=details, **context,
		)
		event_id = record_observation(event)
	except (TypeError, ValueError):
		_invalid()
	except AuditUnavailable:
		frappe.throw(_("Security audit is temporarily unavailable."), frappe.ValidationError)
	return {"event_id": event_id}
