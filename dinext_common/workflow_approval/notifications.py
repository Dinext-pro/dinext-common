"""Immediate and recipient-local grouped Workflow Task email delivery."""

from __future__ import annotations

import hashlib
import html
import json
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.utils import get_datetime, get_system_timezone, get_url_to_form, now_datetime

from dinext_common.email_localization import dinext_email_translate, jinja_email_translator
from dinext_common.workflow_approval.email_access import (
	SCOPE_HEADER, authorized_source, delivery_scope, recipient_user, visible_document,
)
from dinext_common.workflow_approval.email_settings import checked, profile_for_state, value
from dinext_common.workflow_approval.email_templates import domain_email_template

DEFAULT_IMMEDIATE_TEMPLATE = "Dinext Workflow Action"
DEFAULT_DIGEST_TEMPLATE = "Dinext Workflow Digest"
DEFAULT_MAX_DIGEST_BYTES = 10 * 1024 * 1024


def get_timezone(name: str | None) -> ZoneInfo:
	try:
		return ZoneInfo(name or "UTC")
	except ZoneInfoNotFoundError:
		return ZoneInfo("UTC")


def _aware_utc(value: datetime | str) -> datetime:
	value = get_datetime(value) if not isinstance(value, datetime) else value
	if value.tzinfo is None:
		value = value.replace(tzinfo=get_timezone(get_system_timezone()))
	return value.astimezone(timezone.utc)


def _database_datetime(value: datetime) -> datetime:
	return value.astimezone(get_timezone(get_system_timezone())).replace(tzinfo=None)


def _daily_slot_utc(slot_date, send_time: time, zone: ZoneInfo) -> datetime:
	"""Resolve DST gaps forward and choose the first occurrence of duplicate time."""
	naive = datetime.combine(slot_date, send_time)
	for minute_offset in range(181):
		candidate_naive = naive + timedelta(minutes=minute_offset)
		candidate = candidate_naive.replace(tzinfo=zone, fold=0)
		utc = candidate.astimezone(timezone.utc)
		round_trip = utc.astimezone(zone)
		if round_trip.replace(tzinfo=None) == candidate_naive:
			return utc
	raise ValueError("Could not resolve recipient-local digest time")


def latest_due_digest_slot(
	*,
	created_at: datetime,
	now: datetime,
	timezone_name: str,
	unit: str,
	interval: int,
	send_time: time | None = None,
	send_times: tuple[time, ...] = (),
	anchor: datetime,
) -> datetime | None:
	"""Return one latest due slot, naturally coalescing scheduler downtime."""
	if interval <= 0:
		return None
	created_utc = _aware_utc(created_at)
	now_utc = _aware_utc(now)
	anchor_utc = _aware_utc(anchor)
	if unit == "Hours":
		if now_utc < anchor_utc:
			return None
		elapsed_hours = (now_utc - anchor_utc).total_seconds() / 3600
		index = int(elapsed_hours // interval)
		slot = anchor_utc + timedelta(hours=index * interval)
		if slot < created_utc:
			return None
		return slot if slot <= now_utc else None

	times = send_times or ((send_time,) if send_time else ())
	if unit != "Days" or not times:
		return None
	zone = get_timezone(timezone_name)
	now_local = now_utc.astimezone(zone)
	anchor_date = anchor_utc.astimezone(zone).date()
	days_since_anchor = (now_local.date() - anchor_date).days
	aligned_days = days_since_anchor - (days_since_anchor % interval)
	slot_date = anchor_date + timedelta(days=aligned_days)
	candidates = [
		_daily_slot_utc(day, scheduled, zone)
		for day in (slot_date, slot_date - timedelta(days=interval))
		for scheduled in times
	]
	return max((slot for slot in candidates if max(created_utc, anchor_utc) <= slot <= now_utc), default=None)


def make_delivery_key(mode: str, workflow: str, recipient: str, identity: str, *, state: str = "") -> str:
	raw = "\0".join((mode, workflow, recipient, state, identity))
	return hashlib.sha256(raw.encode()).hexdigest()


def _state_email_enabled(task: object) -> bool:
	return profile_for_state(frappe.get_doc("Workflow", task.workflow), task.workflow_state).enabled


def notification_transitions(task: object, workflow: object) -> list:
	"""Use live delivery flags; leave the immutable voting snapshot unchanged."""
	from dinext_common.workflow_approval.engine import domain_handler, eligible_task_transition_uuids

	current = {value(row, "custom_transition_uuid"): row for row in workflow.transitions}
	eligible = eligible_task_transition_uuids(task, workflow=workflow)
	management = domain_handler(value(task, "reference_doctype"), "is_management_transition")
	return [
		row for row in task.available_workflow_transitions
		if (transition := current.get(value(row, "transition_uuid"))) is not None
		and (eligible is None or value(row, "transition_uuid") in eligible)
		and (not management or not management(task.workflow, transition))
		and (task.approver != task.source_owner or checked(value(transition, "send_email_to_creator")))
	]


def recipient_can_read(task: object, source: object, recipient: str) -> bool:
	"""Adapters may require access to a parent used in an email link."""
	from dinext_common.workflow_approval.engine import _has_source_read_permission
	from dinext_common.workflow_approval.scenarios import service

	if service.is_ready() and not service.task_is_current(source, task):
		return False
	with recipient_user(recipient):
		return _has_source_read_permission(source, recipient) and all(
			frappe.get_attr(path)(task, source, recipient) is not False
			for path in frappe.get_hooks("workflow_approval_email_permission") or []
		)


def _delivery_context(task: object, workflow: object):
	from dinext_common.workflow_approval.email_preferences import email_allowed
	if not email_allowed(task.approver):
		return None
	profile = profile_for_state(workflow, task.workflow_state)
	if not profile.enabled or task.status != "Working" or task.round_status != "Open":
		return None
	transitions = notification_transitions(task, workflow)
	if not transitions:
		return None
	user = frappe.db.get_value("User", task.approver, ["email", "enabled"], as_dict=True)
	if not user or not user.enabled or not user.email:
		return None
	source = authorized_source(task, task.approver)
	if source is None:
		return None
	return profile, source, user.email, transitions


def _queued_delivery(key: str) -> bool:
	# Frappe adds its domain to the caller-supplied message-id.
	return bool(key and frappe.db.exists("Email Queue", {"message_id": ("like", key + "%")}))


def _workflow_action(task_name: str, *, for_update: bool = False) -> object | None:
	name = frappe.db.get_value(
		"Workflow Action",
		{"custom_workflow_task": task_name, "status": "Open"},
	)
	return (
		frappe.get_doc("Workflow Action", name, for_update=for_update)
		if name
		else None
	)


def schedule_task_notification(task: object) -> None:
	"""Decide the current mode; immediate work is dispatched after commit."""
	action = _workflow_action(task.name)
	if not action:
		return
	if getattr(frappe.flags, "suppress_workflow_mail", False):
		action.db_set({"custom_notification_suppressed": 1, "custom_notification_status": "Skipped"}, update_modified=False)
		return
	workflow = frappe.get_doc("Workflow", task.workflow)
	profile = profile_for_state(workflow, task.workflow_state)
	if (getattr(frappe.flags, "suppress_workflow_mail", False) or not profile.enabled
		or not notification_transitions(task, workflow)):
		action.db_set({"custom_notification_status": "Skipped", "custom_notification_mode": None}, update_modified=False)
		return
	if action.custom_notification_status == "Enqueued" and _queued_delivery(action.custom_delivery_key):
		return
	from dinext_common.workflow_approval.signed_links import ensure_delivery_key
	ensure_delivery_key(task.name)
	action.db_set({"custom_notification_mode": profile.mode, "custom_notification_status": "Pending"}, update_modified=False)
	if profile.mode == "Immediate":
		frappe.enqueue(send_immediate_notification, task_name=task.name, queue="short",
			enqueue_after_commit=True, now=frappe.flags.in_test)


def _email_choice_key(row: object, current: object, choice_fields=()) -> tuple | None:
	"""Only an identical single-vote outcome may share one email button across roles."""
	if (not current or value(row, "policy") != "Any" or int(value(row, "threshold") or 0) != 1
		or (value(current, "custom_parallel_approval_policy") or "Any") != "Any"):
		return None
	return (
		value(row, "state"), value(row, "action"), value(row, "next_state"),
		checked(value(row, "comment_is_required")), checked(value(row, "auto_complete_unchanged")),
		value(current, "action"), value(current, "next_state"), value(current, "condition") or "",
		checked(value(current, "allow_self_approval")), checked(value(current, "custom_reset_on_change")),
		checked(value(current, "custom_comment_is_required")),
		*(checked(value(current, field)) for field in choice_fields),
	)


def _task_actions(task: object, *, transitions=None, workflow=None) -> list[dict[str, str]]:
	from dinext_common.workflow_approval.signed_links import get_task_action_url
	choice_fields = frappe.get_hooks("workflow_approval_email_choice_fields") or ()
	current = {value(row, "custom_transition_uuid"): row for row in value(workflow, "transitions", [])}
	seen = set()
	actions = []
	for row in transitions if transitions is not None else task.available_workflow_transitions:
		key = _email_choice_key(row, current.get(value(row, "transition_uuid")), choice_fields)
		if key is not None:
			if key in seen:
				continue
			seen.add(key)
		actions.append({"action_name": row.action, "action_link": get_task_action_url(task, row), "next_state": row.next_state})
	return actions


def task_context(task, document_title):
	fields = ("name", "reference_doctype", "reference_name", "workflow", "workflow_state", "status",
		"round_status", "approver", "source_owner", "deadline_due_at")
	return {**{field: value(task, field) for field in fields}, "source_title": document_title}


def workflow_context(workflow):
	return {field: value(workflow, field) for field in ("name", "workflow_name", "document_type")}


def _message_context(task, source, transitions, *, workflow=None):
	from dinext_common.workflow_approval.email_presentation import document_title

	if workflow is None and value(task, "workflow"):
		workflow = frappe.get_doc("Workflow", task.workflow)
	manifest = json.loads(task.round_manifest or "{}")
	doc = source.as_dict(no_private_properties=True)
	context = {**doc, "doc": doc, "workflow_task": task_context(task, document_title(doc, task.approver)),
		"entry_context": manifest.get("entry_context") or {},
		"document_link": get_url_to_form(source.doctype, source.name),
		"actions": _task_actions(task, transitions=transitions, workflow=workflow)}
	with recipient_user(task.approver):
		for adapter_path in frappe.get_hooks("workflow_approval_email_context") or []:
			context.update(frappe.get_attr(adapter_path)(task, source) or {})
	return context


def _language_context(user: str | None):
	from dinext_common.workflow_approval.email_presentation import language_context
	return language_context(user)


def _template_message(
	template_name: str,
	context: dict,
	user: str | None = None,
) -> tuple[str, str]:
	from frappe.utils import format_date, format_datetime, format_time, get_url, markdown
	from frappe.utils.data import global_date_format
	from frappe.utils.jinja import get_jenv, set_filters
	from frappe.website.utils import abs_url
	from jinja2.defaults import DEFAULT_FILTERS, DEFAULT_NAMESPACE
	from jinja2.sandbox import safe_range
	from dinext_common.workflow_approval.email_presentation import prepare_context

	template = frappe.get_doc("Email Template", template_name)
	with _language_context(user) as translate:
		prepared = prepare_context(template_name, context, user)
		template_translate = jinja_email_translator(translate)
		environment = get_jenv().overlay(cache_size=0)
		# A saved template receives the projected mail context and formatting helpers.
		environment.globals = {
			**DEFAULT_NAMESPACE, "range": safe_range, "_": template_translate,
			"frappe": {
				"get_url": get_url,
				"format": frappe.format_value,
				"format_value": frappe.format_value,
				"format_date": global_date_format,
				"utils": {
					"get_url": get_url,
					"get_url_to_form": get_url_to_form,
					"format_date": format_date,
					"format_datetime": format_datetime,
					"format_time": format_time,
				},
			},
		}
		environment.filters = dict(DEFAULT_FILTERS)
		set_filters(environment)
		environment.filters.update(global_date_format=global_date_format, markdown=markdown, abs_url=abs_url)
		prepared["_"] = template_translate
		subject = environment.from_string(template.subject or "").render(prepared)
		message = environment.from_string(template.response_ or "").render(prepared)
		return subject, message


def _sendmail_for_user(user: str, **kwargs):
	with _language_context(user) as translate:
		if kwargs.get("template") == "workflow_action" and (kwargs.get("args") or {}).get("message"):
			kwargs["message"] = kwargs.pop("args")["message"]
			kwargs.pop("template", None)
		kwargs.pop("header", None)
		from dinext_common.workflow_approval.email_presentation import inline_assets, plain_text
		provided = list(kwargs.get("inline_images") or [])
		known = {item.get("filename") for item in provided}
		# The standard footer is formatted later by Frappe; provide its logo bytes
		# now so CID embedding also works when a worker starts outside sites/.
		asset_html = (kwargs.get("message") or "") + '<img embed="assets/dinext_common/images/dinext.png">'
		kwargs["inline_images"] = provided + [item for item in inline_assets(asset_html) if item["filename"] not in known]
		if kwargs.get("message"):
			from frappe.utils import get_url
			body = kwargs.pop("message")
			kwargs["template"] = "dinext_workflow_message"
			kwargs["args"] = dict(message=body, text_message=plain_text(body), sent_label=translate("Sent by"),
				settings_label=translate("Notification settings"),
				settings_url=get_url("/api/method/dinext_common.workflow_approval.email_preferences.open_settings"))
		return frappe.sendmail(**kwargs)


def send_immediate_notification(task_name: str) -> None:
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled

	if not is_engine_enabled():
		return
	task = frappe.get_doc("Workflow Task", task_name, for_update=True)
	from dinext_common.workflow_approval.projections import delivery_snapshot
	if delivery_snapshot(task).get("legacy_unknown"):
		return
	action = _workflow_action(task_name, for_update=True)
	if not action or value(action, "custom_notification_suppressed") or task.status != "Working" or task.round_status != "Open":
		return
	if (
		action.custom_notification_mode == "Immediate"
		and action.custom_notification_status == "Enqueued"
	):
		return
	workflow = frappe.get_doc("Workflow", task.workflow)
	context = _delivery_context(task, workflow)
	if not context:
		action.db_set("custom_notification_status", "Skipped", update_modified=False)
		return
	profile, source, email, transitions = context
	if profile.mode != "Immediate":
		action.db_set({"custom_notification_mode": "Digest", "custom_notification_status": "Pending"}, update_modified=False)
		return
	if _queued_delivery(action.custom_delivery_key):
		action.db_set("custom_notification_status", "Enqueued", update_modified=False)
		return
	try:
		from dinext_common.workflow_approval.signed_links import ensure_delivery_key
		action.custom_delivery_key = ensure_delivery_key(task.name)
		action.db_set("custom_notification_mode", "Immediate", update_modified=False)
		visible = visible_document(source, task.approver)
		with _language_context(task.approver):
			message_context = _message_context(task, visible, transitions, workflow=workflow)
		common_args = {
			"template": "workflow_action",
			"header": "Workflow Action",
		}
		template_name = profile.template
		if not frappe.db.exists("Email Template", template_name):
			template_name = DEFAULT_IMMEDIATE_TEMPLATE
		try:
			subject, message = _template_message(
				template_name,
				message_context,
				task.approver,
			)
		except Exception:
			if template_name == DEFAULT_IMMEDIATE_TEMPLATE:
				raise
			frappe.log_error(
				title=f"Workflow email template fallback: {template_name}",
				reference_doctype="Workflow Task",
				reference_name=task.name,
			)
			subject, message = _template_message(
				DEFAULT_IMMEDIATE_TEMPLATE,
				message_context,
				task.approver,
			)
		if subject:
			common_args["subject"] = subject
		if message:
			common_args["message"] = message
		common_args["attachments"] = []
		if profile.attach_pdf:
			from dinext_common.workflow_approval.email_attachment import attach_workflow_print

			common_args["attachments"].append(attach_workflow_print(source, task.approver))
		common_args["recipients"] = [email]
		common_args["args"] = {
			"actions": message_context["actions"],
			"message": common_args.pop("message", None),
		}
		common_args["reference_doctype"] = task.reference_doctype
		common_args["reference_name"] = task.reference_name
		common_args["message_id"] = action.custom_delivery_key
		common_args["email_headers"] = {SCOPE_HEADER: delivery_scope(task.approver, {task.name: source})}
		_sendmail_for_user(task.approver, **common_args)
		action.db_set("custom_notification_status", "Enqueued", update_modified=False)
	except Exception:
		action.db_set("custom_notification_status", "Failed", update_modified=False)
		frappe.log_error(
			title=f"Workflow approval email failed: {task.name}",
			reference_doctype="Workflow Task",
			reference_name=task.name,
		)
		raise


def _recipient_timezone(user: str) -> str:
	return (
		frappe.db.get_value("User", user, "time_zone")
		or frappe.db.get_single_value("System Settings", "time_zone")
		or "UTC"
	)


def _slot_for_action(action: object, workflow: object, now: datetime) -> datetime | None:
	task = frappe.get_doc("Workflow Task", action.custom_workflow_task)
	profile = profile_for_state(workflow, task.workflow_state)
	if not profile.enabled or profile.mode != "Digest" or not profile.anchor:
		return None
	return latest_due_digest_slot(created_at=_aware_utc(action.creation), now=_aware_utc(now),
		timezone_name=_recipient_timezone(action.user), unit=profile.interval_unit,
		interval=profile.interval_value, send_times=profile.send_times, anchor=_aware_utc(profile.anchor))


def _action_needs_delivery(action: object, workflow: object, now: datetime) -> datetime | None:
	slot = _slot_for_action(action, workflow, now)
	if not slot:
		return None
	last = (
		_aware_utc(action.custom_last_digest_slot)
		if action.custom_last_digest_slot
		else None
	)
	return slot if not last or slot > last else None


def dispatch_due_notifications() -> None:
	"""Re-read policies for open actions and deliver each state independently."""
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled

	if not is_engine_enabled():
		return
	rows = frappe.get_all("Workflow Action", filters={"status": "Open", "custom_workflow_task": ("is", "set")},
		fields=["name", "user", "custom_workflow_task"], order_by="creation asc, name asc")
	groups = defaultdict(list)
	workflows = {}
	for row in rows:
		try:
			action = frappe.get_doc("Workflow Action", row.name)
			task = frappe.get_doc("Workflow Task", row.custom_workflow_task)
			if value(action, "custom_notification_suppressed") or task.status != "Working" or task.round_status != "Open":
				continue
			if task.workflow not in workflows:
				workflows[task.workflow] = frappe.get_doc("Workflow", task.workflow)
			workflow = workflows[task.workflow]
			profile = profile_for_state(workflow, task.workflow_state)
			if not profile.enabled or not notification_transitions(task, workflow):
				continue
			if profile.mode == "Immediate":
				if action.custom_notification_status != "Enqueued":
					send_immediate_notification(task.name)
			else:
				groups[(task.workflow, task.workflow_state, action.user)].append(action)
		except Exception:
			frappe.log_error(title=f"Workflow notification dispatch failed: {row.name}")
	current = now_datetime()
	for (workflow_name, state, recipient), actions in groups.items():
		workflow = workflows[workflow_name]
		due = [(action, slot) for action in actions if (slot := _action_needs_delivery(action, workflow, current))]
		if not due:
			continue
		try:
			send_digest(workflow, recipient, [action for action, _ in due], max(slot for _, slot in due), state=state)
		except Exception:
			for action, _ in due:
				action.db_set("custom_notification_status", "Failed", update_modified=False)
			frappe.log_error(title=f"Workflow approval digest failed: {workflow_name} / {state} / {recipient}")


def digest_item_override(task, source=None, recipient=None):
	if source is not None:
		with recipient_user(recipient):
			for path in frappe.get_hooks("workflow_approval_scoped_digest_item") or []:
				if override := frappe.get_attr(path)(task, source=source, recipient=recipient):
					return override
	for path in frappe.get_hooks("workflow_approval_digest_item") or []:
		if override := frappe.get_attr(path)(task):
			return override
	return {}


def _digest_rows(tasks: list[object], *, permitted=None, workflow=None, sources=None, recipient=None) -> list[dict[str, object]]:
	from dinext_common.workflow_approval.email_presentation import document_title

	if workflow is None and tasks and value(tasks[0], "workflow"):
		workflow = frappe.get_doc("Workflow", tasks[0].workflow)
	grouped: dict[str, dict[str, object]] = {}
	for task in tasks:
		source = sources.get(task.name) if sources is not None else None
		row: dict[str, object] = {
			"group_key": f"{task.reference_doctype}:{task.reference_name}",
			"doctype": task.reference_doctype,
			"name": task.reference_name,
			"title": document_title(source.as_dict(), recipient) if source is not None else task.source_title,
			"link": get_url_to_form(task.reference_doctype, task.reference_name),
			"actions": _task_actions(task, transitions=permitted.get(task.name) if permitted is not None else None, workflow=workflow),
			"count": 1,
			"tasks": [task.name],
		}
		row.update(digest_item_override(task, source, recipient))
		key = str(row.pop("group_key"))
		if key in grouped:
			grouped[key]["count"] = int(grouped[key]["count"]) + 1
			grouped[key]["tasks"].append(task.name)
		else:
			grouped[key] = row
	return [grouped[key] for key in sorted(grouped)]


def _default_digest_html(rows: list[dict[str, object]], heading: str) -> str:
	items = "".join(
		"<li><a href='{link}'>{title}</a>{count}</li>".format(
			link=html.escape(str(row["link"]), quote=True),
			title=html.escape(str(row["title"])),
			count=f" ({row['count']})" if int(row["count"]) > 1 else "",
		)
		for row in rows
	)
	return f"<p>{html.escape(heading)}</p><ul>{items}</ul>"


def send_digest(
	workflow: object,
	recipient: str,
	actions: list[object],
	slot: datetime,
	*, state: str | None = None,
) -> None:
	"""Send all currently active tasks, without truncation, for one workflow."""
	active_actions = []
	tasks = []
	permitted = {}
	sources = {}
	profile = None
	delivery_key = None
	for action in sorted(actions, key=lambda item: item.custom_workflow_task):
		task = frappe.get_doc("Workflow Task", action.custom_workflow_task, for_update=True)
		if task.approver != recipient:
			continue
		refreshed = _workflow_action(
			action.custom_workflow_task,
			for_update=True,
		)
		if not refreshed or value(refreshed, "custom_notification_suppressed"):
			continue
		last_slot = (
			_aware_utc(refreshed.custom_last_digest_slot)
			if refreshed.custom_last_digest_slot
			else None
		)
		context = _delivery_context(task, workflow)
		if not context:
			continue
		current_profile, source, _email, transitions = context
		state = state or task.workflow_state
		if task.workflow_state != state or current_profile.mode != "Digest" or (last_slot and last_slot >= _aware_utc(slot)):
			continue
		profile = current_profile
		delivery_key = make_delivery_key("Digest", workflow.name, recipient, slot.isoformat(), state=state)
		# Links must bind to this delivery, not the previous digest's key.
		refreshed.db_set("custom_delivery_key", delivery_key, update_modified=False)
		active_actions.append(refreshed)
		tasks.append(task)
		sources[task.name] = source
		permitted[task.name] = transitions
	if not tasks:
		return
	visible_sources = {name: visible_document(source, recipient) for name, source in sources.items()}
	with _language_context(recipient):
		rows = _digest_rows(tasks, permitted=permitted, workflow=workflow, sources=visible_sources, recipient=recipient)
	rows_by_task = {name: row["title"] for row in rows for name in row["tasks"]}
	domain_template = domain_email_template(tasks, "digest_template")
	template_name = profile.digest_template or domain_template or DEFAULT_DIGEST_TEMPLATE
	context = {
		"workflow": workflow_context(workflow),
		"recipient": recipient,
		"tasks": [task_context(task, rows_by_task[task.name]) for task in tasks],
		"rows": rows,
		"slot": slot,
		"workflow_state": state,
	}
	if not frappe.db.exists("Email Template", template_name):
		template_name = domain_template or DEFAULT_DIGEST_TEMPLATE
	try:
		if template_name == domain_template and not frappe.db.exists("Email Template", template_name):
			from dinext_common.workflow_approval.email_presentation import render_standard

			subject, message = render_standard(template_name, context, recipient)
		else:
			subject, message = _template_message(template_name, context, recipient)
	except Exception:
		if template_name == DEFAULT_DIGEST_TEMPLATE:
			raise
		frappe.log_error(
			title=f"Workflow digest template fallback: {template_name}",
			reference_doctype="Workflow",
			reference_name=workflow.name,
		)
		if frappe.db.exists("Email Template", DEFAULT_DIGEST_TEMPLATE):
			subject, message = _template_message(
				DEFAULT_DIGEST_TEMPLATE,
				context,
				recipient,
			)
		else:
			subject = dinext_email_translate("Pending workflow approvals", recipient)
			message = _default_digest_html(rows, subject)
	if not subject and not message:
		subject = dinext_email_translate("Pending workflow approvals", recipient)
		message = _default_digest_html(rows, subject)
	max_bytes = int(
		frappe.conf.get(
			"workflow_approval_max_digest_bytes",
			DEFAULT_MAX_DIGEST_BYTES,
		)
	)
	rendered_bytes = len(subject.encode("utf-8")) + len(message.encode("utf-8"))
	if rendered_bytes > max_bytes:
		raise frappe.ValidationError(
			_("Workflow digest is {0} bytes; configured maximum is {1}").format(
				rendered_bytes,
				max_bytes,
			)
		)
	user = frappe.db.get_value(
		"User",
		recipient,
		["email", "enabled"],
		as_dict=True,
	)
	email = user.email if user and user.enabled else None
	if not email:
		return
	if not _queued_delivery(delivery_key):
		_sendmail_for_user(recipient, recipients=[email],
			subject=subject, message=message, header="Workflow Action",
			reference_doctype="Workflow", reference_name=workflow.name, message_id=delivery_key,
			email_headers={SCOPE_HEADER: delivery_scope(recipient, sources)})
	for action in active_actions:
		action.db_set(
			{
				"custom_last_digest_slot": _database_datetime(slot),
				"custom_delivery_key": delivery_key,
				"custom_notification_status": "Enqueued",
			},
			update_modified=False,
		)
