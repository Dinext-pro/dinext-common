"""Upgrade installed leave profiles and attach open applications to Dinext Workflow."""

import json

import frappe

from dinext_common.portal import leave, leave_setup
from dinext_common.workflow_approval.lifecycle import is_engine_enabled

# Names belong to the original installer only. The live profile uses state row identities.
_OLD_FINAL = ("Planned Leave Pending Approval", "Unplanned Leave Pending Approval")


def _remove_cutoff(condition, start):
	"""Remove only the installer-generated comparison, including inside an override."""
	if not condition or not start:
		return condition
	check = f"frappe.utils.get_datetime(doc.creation) >= frappe.utils.get_datetime({start!r})"
	return condition.replace(f"(not doc.creation or {check}) and ", "").replace(
		f" and doc.creation and {check}", ""
	)


def _rule(row):
	# A customer may have assigned different approvers, deadlines or policies.
	return {k: v for k, v in row.get_valid_dict().items() if k not in {
		"name", "idx", "state", "custom_transition_uuid", "creation", "modified", "modified_by", "owner",
	}}


def _combine_final(workflow, profile):
	states = {row.state: row for row in workflow.states}
	if not all(key in states for key in _OLD_FINAL) or leave_setup.FINAL in states:
		return False
	keep, remove = (states[key] for key in _OLD_FINAL)
	outgoing = [[_rule(t) for t in workflow.transitions if t.state == key] for key in _OLD_FINAL]
	if _rule(keep) != _rule(remove) or outgoing[0] != outgoing[1]:
		return False
	if not frappe.db.exists("Workflow State", leave_setup.FINAL):
		styles = {frappe.db.get_value("Workflow State", key, "style") for key in _OLD_FINAL}
		frappe.get_doc(dict(
			doctype="Workflow State", workflow_state_name=leave_setup.FINAL,
			style=styles.pop() if len(styles) == 1 else "",
		)).insert()

	workflow.remove(remove)
	keep.state = leave_setup.FINAL
	for row in list(workflow.transitions):
		if row.state == remove.state:
			workflow.remove(row)
			continue
		if row.state in _OLD_FINAL:
			row.state = keep.state
		if row.next_state in _OLD_FINAL:
			row.next_state = keep.state
	for field in ("visible", "decisions", "editable"):
		profile[field] = list(dict.fromkeys(
			keep.name if key == remove.name else key for key in profile[field]
		))
	profile["final"] = keep.name
	return True


def upgrade_profile(profile):
	"""Keep unrelated workflow and reminder conditions intact."""
	start = profile.pop("start", None)
	workflow = frappe.get_doc("Workflow", profile["workflow"], for_update=True)
	combined = _combine_final(workflow, profile)
	condition = _remove_cutoff(workflow.custom_activation_condition, start)
	if combined or condition != workflow.custom_activation_condition:
		workflow.custom_activation_condition = condition
		workflow.save()
		frappe.clear_document_cache("Workflow", workflow.name)
	if start:
		notice = frappe.get_doc("Notification", profile["reminder"], for_update=True)
		condition = _remove_cutoff(notice.condition, start)
		if condition != notice.condition:
			notice.condition = condition
			notice.save()
	return combined


def _merge_filter(widget):
	from dinext_common.portal.cabinets.merge_team_widgets import options

	if not isinstance(widget, dict):
		return False
	raw = widget.get("options")
	values = raw if isinstance(raw, dict) else options(widget)
	states = values.get("leave_states")
	if not isinstance(states, list) or not all(isinstance(s, str) for s in states):
		return False
	if not any(s in _OLD_FINAL for s in states):
		return False
	values["leave_states"] = list(dict.fromkeys(
		leave_setup.FINAL if state in _OLD_FINAL else state for state in states
	))
	if isinstance(raw, str):
		widget["options"] = json.dumps(values, ensure_ascii=False)
	return True


def _update_filters():
	from dinext_common.dinext_dashboard import layouts, shared_settings

	for dt in (layouts.LAYOUT, layouts.PRESET):
		if not frappe.db.exists("DocType", dt):
			continue
		for record in frappe.db.get_values(
			dt, filters={"definition": ["like", "%leave_states%"]},
			fieldname=["name", "definition"], as_dict=True, for_update=True,
		):
			definition = json.loads(record.definition)
			widgets = [definition]
			if dt == layouts.LAYOUT:
				widgets = [
					*definition.get("widgets", {}).values(),
					*definition.get("navigation", {}).get("widgets", {}).values(),
				]
			changed = False
			for widget in widgets:
				if _merge_filter(widget):
					changed = True
				if isinstance(widget, dict) and _merge_filter(widget.get(shared_settings.KEY)):
					changed = True
			if changed:
				frappe.db.set_value(dt, record.name, "definition", json.dumps(definition, ensure_ascii=False))


def enroll_open(company, profiles, *, combined=False):
	"""Keep running processes and use the normal engine to prepare missing assignments."""
	from dinext_common.workflow_approval import engine
	from dinext_common.workflow_approval.scenarios import service

	profile = profiles[company]
	workflow = frappe.get_cached_doc("Workflow", profile["workflow"])
	if not workflow.is_active or not is_engine_enabled():
		return
	field = workflow.workflow_state_field
	states = {row.name: row.state for row in workflow.states}
	final = states.get(profile.get("final"))
	filters = {"status": "Open", "docstatus": 0}
	if company != leave.SITE:
		filters["company"] = company
	elif exclusions := [key for key in profiles if key]:
		filters["company"] = ["not in", exclusions]

	for name in frappe.get_all(leave.DOCTYPE, filters=filters, pluck="name", order_by="name"):
		doc = frappe.get_doc(leave.DOCTYPE, name, for_update=True)
		if doc.status != "Open" or doc.docstatus:
			continue
		with service.migration_source_scope(doc):
			context = service.get_context(doc)
			if context["workflow"] != workflow.name:
				continue
			process = context["process_id"]
			had_tasks = process and frappe.db.exists("Workflow Task", {
				"workflow_process": process, "status": "Working",
			})
			if had_tasks and not combined:
				continue
			stage = doc.get(field)
			if combined and stage in _OLD_FINAL:
				frappe.db.set_value(leave.DOCTYPE, name, field, final, update_modified=False)
				if process:
					frappe.db.set_value("Workflow Process", process, "current_state", final, update_modified=False)
				stage = final
			elif not process and not stage and doc.leave_approver and final:
				# Native HRMS Open requests already sent to a manager await a final decision.
				employee = frappe.db.get_value("Employee", {
					"name": doc.employee, "company": doc.company, "status": "Active",
				}, ["user_id", "leave_approver"], as_dict=True)
				approver = employee and leave.active_approver(employee)
				if approver and approver != doc.leave_approver:
					leave.assign_approver(doc, approver)
				frappe.db.set_value(leave.DOCTYPE, name, field, final, update_modified=False)
				stage = final
			try:
				engine.reconcile_source(
					doc, apply_automatic=False, preserve_stored_state=stage in states.values(),
				)
			except engine.NoEligibleApproversError as exc:
				# Leave the process prepared until HR fills in the missing assignment.
				if had_tasks:
					raise
				frappe.msgprint(str(exc))


def execute():
	profiles = leave.profiles(for_update=True)
	if not profiles or "hrms" not in frappe.get_installed_apps():
		return
	combined = {company: upgrade_profile(profile) for company, profile in profiles.items()}
	frappe.db.set_global(leave.CONFIG, frappe.as_json(profiles))
	if any(combined.values()):
		_update_filters()
	for company in profiles:
		enroll_open(company, profiles, combined=combined[company])
	frappe.clear_cache(doctype=leave.DOCTYPE)
