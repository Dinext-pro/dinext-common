import frappe
from frappe import _

from dinext_common.infosec import journal, rotation, settings
from dinext_common.infosec.events import STREAMS, AuditUnavailable, value_text
from dinext_common.infosec.export_context import selection_id
from dinext_common.infosec.journal import JournalPage
from dinext_common.infosec.recorder import make_event, record_change, record_observation

_ACCESS_KIND = {
	"application": "journal.read", "administrative": "journal.read", "export": "journal.export",
	"snapshot": "journal.snapshot", "rotation": "journal.rotate", "policy": "policy.change",
	"workspace": "journal.status",
}


def _event(action, outcome, *, target_type=None, target_name=None, export=None, independent=True, **details):
	if action in STREAMS:
		details["stream"] = action
	context = {"result_code": "permission_denied"} if outcome == "denied" else {}
	if action == "export" and "stream" in details:
		context["export"] = {"report_type": "audit_journal", "format": "JSON", **(export or {})}
	target_kind = "doctype" if target_type in journal.JOURNALS.values() else None
	return make_event(
		_ACCESS_KIND[action], outcome, target_type=target_type, target_name=target_name,
		details={"operation": "read" if action in STREAMS else action, **details},
		context=context, target_kind=target_kind, independent_identity=independent,
	)


def can_read_journal(stream):
	from dinext_common.infosec.workspace import REPORTS

	if not settings.can(stream):
		return False
	try:
		report = frappe.get_doc("Report", REPORTS[stream])
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return False
	return not report.disabled and report.is_permitted() and frappe.has_permission(report.ref_doctype, "report")


def authorize(action, *, target_type=None, target_name=None, stream=None):
	permitted = can_read_journal(action) if action in STREAMS else settings.can(action)
	if permitted and (action != "export" or stream is None or can_read_journal(stream)):
		return
	if action in _ACCESS_KIND:
		details = {"stream": stream} if stream is not None else {}
		record_observation(_event(
			action, "denied", target_type=target_type, target_name=target_name, **details,
		), force=True)
	raise frappe.PermissionError(_("You do not have permission for this audit operation."))


def _journal_page(action, stream, filters, cursor):
	journal.check_stream(stream)
	authorize(action, target_type=journal.JOURNALS[stream], stream=stream)
	details = {"stream": stream}
	export = {}
	try:
		if action == "export":
			equality, lower, upper, _limit = journal._filters(filters)
			reference = selection_id("audit_journal", "JSON", {
				"stream": stream,
				"equality": {name: value for name, value in equality.items() if value is not None},
				"from": lower[0].isoformat() if lower else None,
				"to": [upper[0].isoformat(), upper[1]] if upper else None,
			})
			if reference:
				export["selection_id"] = reference
		page = journal.read_page(stream, filters=filters, cursor=cursor)
		if action == "export" and page.get("skipped_invalid"):
			raise AuditUnavailable(_("The selected audit page contains invalid records."))
	except Exception:
		record_observation(_event(
			action, "failure", target_type=journal.JOURNALS[stream], export=export, **details,
		), force=True)
		raise
	row_count = len(page["rows"])
	if action == "export":
		export["row_count"] = row_count
	record_observation(_event(
		action, "success", target_type=journal.JOURNALS[stream], count=row_count, export=export, **details,
	), force=True)
	return page


@frappe.whitelist(methods=["GET", "POST"])
def read_audit_events(stream: str, filters: dict | str | None = None, cursor: str | None = None) -> JournalPage:
	"""Return an audited, permission-checked page from one journal."""
	return _journal_page(stream, stream, filters, cursor)


@frappe.whitelist(methods=["POST"])
def export_audit_events(
	stream: str, filters: dict | str | None = None, cursor: str | None = None,
) -> JournalPage:
	"""Export one permission-checked page from the selected journal."""
	return _journal_page("export", stream, filters, cursor)


@frappe.whitelist(methods=["POST"])
def request_rotation(stream: str, reason: str) -> rotation.RotationStatus:
	"""Seal the selected generation and schedule confirmation."""
	journal.check_stream(stream)
	authorize("rotation", target_type=journal.JOURNALS[stream])
	reason = value_text(reason, limit=256, required=True)
	policy = settings.get_settings()
	if not policy.archive_adapter:
		record_observation(_event(
			"rotation", "failure", target_type=journal.JOURNALS[stream], stream=stream,
			phase="archive_unconfigured",
		), force=True)
		raise frappe.ValidationError(_("Configure a registered audit archive adapter before rotating a journal."))
	expected = journal.generation_state(stream)["name"]
	try:
		state = rotation.seal_generation(
			stream, settings.current_user(), reason, policy.archive_adapter,
			expected_generation=expected, replace_adapter=True,
		)
	except frappe.ValidationError:
		record_observation(_event(
			"rotation", "failure", target_type=journal.JOURNALS[stream], stream=stream,
			phase="archive_unavailable", generation=expected, archive_adapter=policy.archive_adapter,
		), force=True)
		raise
	if state["generation"] != expected:
		record_observation(_event(
			"rotation", "success", target_type=journal.JOURNALS[stream], stream=stream,
			phase="generation_advanced", generation=expected, reason=reason,
		), force=True)
		return state
	record_change(_event(
		"rotation", "pending", target_type=journal.JOURNALS[stream], stream=stream, reason=reason,
		generation=state["generation"], archive_adapter=policy.archive_adapter, independent=False,
	), force=True)
	return state


@frappe.whitelist(methods=["GET", "POST"])
def get_rotation_status(stream: str) -> rotation.RotationStatus:
	journal.check_stream(stream)
	authorize("rotation", target_type=journal.JOURNALS[stream])
	state = rotation.status(stream)
	record_observation(_event(
		"rotation", "success", target_type=journal.JOURNALS[stream], stream=stream, phase="status",
	), force=True)
	return state


@frappe.whitelist(methods=["GET", "POST"])
def read_snapshot(snapshot_id: str) -> dict:
	"""Return preserved history after a separate permission and audit check."""
	from dinext_common.infosec.deletion import get_snapshot

	authorize("snapshot", target_type="Information Security Snapshot")
	snapshot_id = value_text(snapshot_id, required=True)
	try:
		snapshot = get_snapshot(snapshot_id)
	except Exception:
		record_observation(_event(
			"snapshot", "failure", target_type="Information Security Snapshot", snapshot_id=snapshot_id,
		), force=True)
		raise
	record_observation(_event(
		"snapshot", "success", target_type="Information Security Snapshot", snapshot_id=snapshot_id,
	), force=True)
	return snapshot


@frappe.whitelist(methods=["GET", "POST"])
def get_integrity_status() -> dict:
	"""Show the last configured integrity check outcome."""
	authorize("policy", target_type=settings.SETTINGS)
	current = rotation.integrity_status()
	record_observation(_event("workspace", "success", target_type=settings.SETTINGS, operation="integrity"), force=True)
	return current
