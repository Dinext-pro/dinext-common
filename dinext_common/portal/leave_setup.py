"""Explicit, repeatable provisioning of editable Desk workflows for an entire site or a company."""

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from dinext_common.portal import leave
from dinext_common.workflow_approval.lifecycle import is_engine_enabled

# These are initial Desk labels. Runtime permissions come from Workflow, not translated labels.
DRAFT = "Leave Draft"
PENDING = "Leave Plan Pending"
AGREED = "Leave Plan Agreed"
REVISION = "Leave Revision Requested"
CONFIRM = "Planned Leave Pending Approval"
DIRECT = "Unplanned Leave Pending Approval"
POSTED = "Leave Approved"
WITHDRAWN = "Leave Withdrawn"

# Evaluate the translations as part of the native notification. Both the
# installer and the scheduled job can use a language other than the owner's.
REMINDER_TITLE = '{{ _("Confirm leave dates", lang=frappe.db.get_value("User", doc.owner, "language")) }}'
REMINDER_BODY = (
	'{{ _("Confirm your planned leave dates in the application.", '
	'lang=frappe.db.get_value("User", doc.owner, "language")) }}'
)


def _state(name, role, status=None):
	row = dict(state=name, allow_edit=role, doc_status="1" if status == "Approved" else "0")
	if status:
		row.update(update_field="status", update_value=status)
	return row


def _transitions(planned_types, reminder, employee_role, approver_role):
	annual = f"doc.leave_type in {planned_types!r}"
	days = f"frappe.db.get_value('Notification', {reminder!r}, 'days_in_advance')"
	early = (
		"frappe.utils.get_datetime(doc.from_date).date() >= "
		f"frappe.utils.add_to_date(frappe.utils.now_datetime(), days={days}).date()"
	)

	def transition(state, action, target, *, manager=False, when="", comment=False):
		if manager:
			condition = (
				"frappe.session.user == doc.leave_approver and "
				"doc.leave_approver == frappe.db.get_value('Employee', doc.employee, 'leave_approver')"
			)
			source = dict(custom_approver_source="User Field", custom_approver_field="leave_approver")
		else:
			condition = "doc.owner == frappe.session.user"
			source = dict(custom_approver_source="Registered Source", custom_approver_provider=leave.APPLICANT)
		return dict(
			state=state, action=action, next_state=target,
			allowed=approver_role if manager else employee_role,
			condition=f"({condition}) and ({when})" if when else condition,
			allow_self_approval=int(not manager), custom_comment_is_required=int(comment),
			custom_reset_on_change=1, custom_auto_complete_unchanged=0,
			custom_parallel_approval_policy="Any", **source,
		)

	for state in (DRAFT, REVISION):
		yield transition(state, "Request Leave Plan Approval", PENDING, when=f"{annual} and {early}")
		yield transition(state, "Request Unplanned Leave" if state == DRAFT else "Request Final Approval", DIRECT)
	yield transition(PENDING, "Approve Leave Plan", AGREED, manager=True, when=early)
	yield transition(PENDING, "Approve and Submit Leave", POSTED, manager=True, when=f"not ({early})")
	yield transition(AGREED, "Confirm Leave Dates", CONFIRM)
	for state in (CONFIRM, DIRECT):
		yield transition(state, "Approve and Submit Leave", POSTED, manager=True)
	for state in (PENDING, CONFIRM, DIRECT):
		yield transition(state, "Return Leave for Revision", REVISION, manager=True, comment=True)
	for state in (AGREED, PENDING, CONFIRM, DIRECT):
		yield transition(state, "Revise Leave Dates", REVISION)
	for state in (DRAFT, REVISION, PENDING, AGREED, CONFIRM, DIRECT):
		yield transition(state, "Withdraw Leave Request", WITHDRAWN)


def company_exclusion(company):
	"""The notification evaluator has no Workflow selector."""
	return f"doc.company != {company!r} and "


def configure_site(planned_types, **options):
	"""Install the fallback for new applications in all companies, including future ones."""
	return _configure(leave.SITE, planned_types, **options)


def configure(company, planned_types, **options):
	"""Keep the existing explicit, company-scoped entry point."""
	if not company:
		frappe.throw(_("Select a company and a positive notice period."))
	return _configure(company, planned_types, **options)


def _configure(
	company, planned_types, *, notice_days=14, state_field="custom_leave_stage",
	employee_role="Employee", approver_role="Leave Approver", order=None,
):
	"""Run once explicitly with bench execute. Repeat calls keep customer-owned rules."""
	frappe.only_for("System Manager")
	if not is_engine_enabled() or "hrms" not in frappe.get_installed_apps():
		frappe.throw(_("Enable Dinext Workflow and HRMS before configuring leave planning."))
	profiles = leave.profiles(for_update=True)
	if company in profiles:
		return profiles[company]["workflow"]
	types = frappe.parse_json(planned_types) if isinstance(planned_types, str) else planned_types
	if not isinstance(types, list) or not types or not all(
		isinstance(item, str) and frappe.db.exists("Leave Type", item) for item in types
	):
		frappe.throw(_("Select valid leave types."))
	site = company == leave.SITE
	if (not site and not frappe.db.exists("Company", company)) or cint(notice_days) <= 0:
		frappe.throw(_("Select a company and a positive notice period."))
	if not all(frappe.db.exists("Role", role) for role in (employee_role, approver_role)):
		frappe.throw(_("Select valid workflow roles."))
	if not isinstance(state_field, str) or not state_field.isidentifier():
		frappe.throw(_("Select a workflow state field."))
	df = frappe.get_meta(leave.DOCTYPE).get_field(state_field)
	if df and (df.fieldtype != "Link" or df.options != "Workflow State"):
		frappe.throw(_("Select a workflow state field."))
	if not df and not state_field.startswith("custom_"):
		frappe.throw(_("Select a workflow state field."))
	existing = frappe.get_all("Workflow", filters={"document_type": leave.DOCTYPE}, pluck="custom_selection_order")
	if not order:
		# Leave room before the fallback for later company-specific workflows.
		order = max(map(cint, existing), default=0) + 100 if site else next(
			i for i in range(1, len(existing) + 2) if i not in existing
		)
	name = "Leave Planning" if site else f"Leave Planning - {company}"
	reminder = "Confirm Leave" if site else f"Confirm Leave - {company}"
	start = str(now_datetime())
	scope = "" if site else f"doc.company == {company!r} and "
	cutover = f"frappe.utils.get_datetime(doc.creation) >= frappe.utils.get_datetime({start!r})"
	activation = f"{scope}(not doc.creation or {cutover}) and doc.status == 'Open'"
	notice = f"{scope}doc.{state_field} == {AGREED!r} and doc.status == 'Open' and doc.creation and {cutover}"
	if site and profiles:
		notice = f"doc.company not in {sorted(profiles)!r} and {notice}"
	if not site and leave.SITE in profiles:
		default = profiles[leave.SITE]
		if cint(order) >= frappe.db.get_value("Workflow", default["workflow"], "custom_selection_order"):
			frappe.throw(_("Choose a selection order before the site leave workflow."))
		if frappe.db.exists(leave.DOCTYPE, {
			"company": company, "status": "Open", "creation": [">=", default["start"]],
		}):
			frappe.throw(_("Complete open leave requests before changing their workflow."))
		rule = frappe.get_doc("Notification", default["reminder"], for_update=True)
		rule.condition = f"{company_exclusion(company)}({rule.condition or 'True'})"
		rule.save()
	states = [
		_state(DRAFT, employee_role), _state(PENDING, approver_role), _state(AGREED, employee_role),
		_state(REVISION, employee_role), _state(CONFIRM, approver_role), _state(DIRECT, approver_role),
		_state(POSTED, approver_role, "Approved"), _state(WITHDRAWN, employee_role, "Cancelled"),
	]
	transitions = list(_transitions(types, reminder, employee_role, approver_role))
	for dt, field, names in (
		("Workflow State", "workflow_state_name", {s["state"] for s in states}),
		("Workflow Action Master", "workflow_action_name", {t["action"] for t in transitions}),
	):
		for label in sorted(names):
			if not frappe.db.exists(dt, label):
				frappe.get_doc({"doctype": dt, field: label}).insert()
	workflow = frappe.get_doc(dict(
		doctype="Workflow", workflow_name=name, document_type=leave.DOCTYPE, workflow_state_field=state_field,
		is_active=1, custom_selection_order=order, custom_activation_condition=activation,
		custom_recheck_approver_eligibility=1, states=states, transitions=transitions,
	)).insert()
	notification = frappe.get_doc(dict(
		doctype="Notification", name=reminder, enabled=1, channel="System Notification",
		document_type=leave.DOCTYPE, event="Days Before", date_changed="from_date",
		days_in_advance=cint(notice_days), recipients=[dict(receiver_by_document_field="owner")],
		condition=notice,
		subject=REMINDER_TITLE, notification_title=REMINDER_TITLE,
		message=REMINDER_BODY, notification_message=REMINDER_BODY,
	)).insert()
	if notification.name != reminder:
		frappe.throw(_("The leave reminder name must be unique."))
	# Store child identities so editing the workflow labels does not change the portal policy.
	rows = {row.state: row.name for row in workflow.states}
	profiles[company] = dict(
		workflow=workflow.name, start=start, reminder=reminder,
		visible=[rows[k] for k in (AGREED, CONFIRM, DIRECT, POSTED)],
		editable=[rows[k] for k in (DRAFT, REVISION)],
		decisions=[rows[k] for k in (PENDING, CONFIRM, DIRECT)],
		pending=rows[PENDING],
	)
	frappe.db.set_global(leave.CONFIG, frappe.as_json(profiles))
	frappe.clear_cache(doctype=leave.DOCTYPE)
	return workflow.name
