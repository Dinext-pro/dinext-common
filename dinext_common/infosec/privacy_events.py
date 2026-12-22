"""Create minimized events for the existing Information Security audit pipeline."""

import frappe

from dinext_common.infosec import settings
from dinext_common.infosec.identity import document_reference as opaque_reference
from dinext_common.infosec.recorder import make_event, record_change, record_observation


def is_disclosure(event):
	return (
		event.kind in {"privacy.access", "privacy.export"}
		and event.outcome == "success"
		and event.details.get("disclosed") is True
	)


def record_access(
	resource, outcome, *, operation, relation="unknown", fields=(), categories=(), owner_id=None,
	target_id=None, disclosed=False, response_status=None, channel="application",
):
	if not settings.is_enabled():
		return None
	context = {"target_id": target_id} if target_id else {}
	if owner_id:
		context["data_owner_id"] = owner_id
	return record_observation(make_event(
		"privacy.access", outcome, target_type="Privacy Resource", target_name=resource, target_kind="other",
		details={
			"operation": operation, "channel": channel, "relation": relation,
			"fields": fields if disclosed else (), "categories": categories if disclosed else (),
			"disclosed": disclosed,
		},
		context=context, response_status=response_status, independent_identity=True,
	), force=True)


def record_consent(operation, *, policy, version):
	if settings.is_enabled():
		return record_change(make_event(
			"privacy.consent", "success", target_type="Privacy Consent Policy", target_name=policy,
			target_kind="other", details={"operation": operation, "policy_version": str(version)},
		), force=True)


def record_export(operation, *, disclosed=False, count=None, sources=()):
	if not settings.is_enabled():
		return None
	record = record_observation if operation == "download" else record_change
	resources = frappe.get_all("Privacy Resource", {
		"enabled": 1, "personal_data_source": ["in", list(sources)],
	}, pluck="name", limit_page_length=256, order_by="name") if disclosed and sources else []
	return record(make_event(
		"privacy.export", "success", target_type="Personal Data Download Request", target_kind="other",
		details={
			"operation": operation, "disclosed": disclosed and operation == "download",
			"format": "JSON", "count": count, "resources": resources,
		},
		independent_identity=operation == "download",
	), force=True)


def record_configuration(doc, method=None):
	if not settings.is_enabled():
		return None
	if method in {"on_trash", "after_delete"}:
		operation = "delete"
	elif method == "on_submit":
		operation = "publish"
	else:
		operation = "update" if doc.get_doc_before_save() else "create"
	return record_change(make_event(
		"policy.change", "success", target_type=doc.doctype, target_name=doc.name,
		target_kind="other", details={"operation": operation},
	), force=True)
