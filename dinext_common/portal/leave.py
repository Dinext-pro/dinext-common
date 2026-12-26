"""Leave policy adapters for the portal. Dinext Workflow owns all transitions."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate

DOCTYPE = "Leave Application"
CONFIG = "dinext_leave_planning"
APPLICANT = "Leave Applicant"


def profiles(*, for_update=False):
	# A concurrent request can repopulate the global defaults cache before the
	# setup transaction commits. Routing and write guards require the same snapshot.
	value = frappe.db.get_value(
		"DefaultValue", {"parent": "__global", "defkey": CONFIG}, "defvalue", for_update=for_update,
	)
	return frappe.parse_json(value or "{}")


def policy(company):
	config = profiles().get(company)
	if not config:
		return None
	workflow = frappe.get_cached_doc("Workflow", config["workflow"])
	states = {row.name: row.state for row in workflow.states}
	return frappe._dict(
		workflow=workflow.name, field=workflow.workflow_state_field, start=get_datetime(config["start"]),
		reminder=config["reminder"], pending=states.get(config["pending"]),
		states=[
			row.state for row in workflow.states
			if row.update_field != "status" or row.update_value != "Cancelled"
		],
		status_updates={row.state: row.update_value for row in workflow.states if row.update_field == "status"},
		**{key: [states[k] for k in config[key] if k in states] for key in ("editable", "decisions", "visible")},
	)


def resolve_applicant(doc, transition, provider, *, for_update=False):
	if provider == APPLICANT and doc.owner == frappe.db.get_value("Employee", doc.employee, "user_id"):
		return [doc.owner]
	return []


def load_applicant_approver(doc, method=None):
	"""Supply HRMS's required form link without assigning a draft to the manager."""
	if doc.leave_approver or doc.status != "Open" or doc.owner != frappe.session.user or not doc.creation:
		return
	config = policy(doc.company)
	if not config or get_datetime(doc.creation) < config.start or doc.get(config.field) not in config.states:
		return
	# Desk runs the mandatory-field check before calling Workflow, including after
	# a save. Only project the assigned approver onto this applicant's form.
	approver = frappe.db.get_value("Employee", {
		"name": doc.employee, "company": doc.company, "user_id": doc.owner, "status": "Active",
	}, "leave_approver")
	if approver:
		doc.leave_approver = approver
		doc.leave_approver_name = frappe.get_cached_value("User", approver, "full_name")


def validate(doc, method=None):
	"""Protect the requester and accounting fields, including direct form/API writes."""
	from dinext_common.workflow_approval.scenarios.compat import is_authorized_finalization, transition_execution
	from dinext_common.workflow_approval.scenarios.service import get_context

	old = doc.get_doc_before_save()
	company = old.company if old else doc.company
	if old and company != doc.company and (company in profiles() or doc.company in profiles()):
		frappe.throw(_("The employee or company cannot change after saving."))
	config = policy(company)
	if not config or (old and get_datetime(old.creation) < config.start):
		return
	staff = frappe.db.get_value(
		"Employee", doc.employee,
		["user_id", "company", "leave_approver", "status", "employee_number", "designation", "department"], as_dict=True,
	)
	if not staff or staff.status != "Active" or doc.company != staff.company or company != doc.company:
		frappe.throw(_("Select an active employee in this company."))
	if old and (doc.employee != old.employee or doc.owner != old.owner or doc.leave_type != old.leave_type):
		frappe.throw(_("The applicant and leave type cannot change after saving."))
	if not staff.user_id or not staff.leave_approver or staff.user_id == staff.leave_approver or not (
		frappe.db.get_value("User", staff.leave_approver, "enabled")
	):
		frappe.throw(_("Assign an active leave approver to this employee."))
	if doc.leave_approver and doc.leave_approver != staff.leave_approver and (
		not old or old.leave_approver != doc.leave_approver
	):
		frappe.throw(_("The leave approver must match the employee record."))
	transition = is_authorized_finalization(doc)
	if transition:
		# HRMS status has permlevel 1. Frappe restores its old value before validation
		# for employees, including during a legitimate withdrawal. Only replay the
		# target state's configured update in the exact authorized Workflow vote.
		execution = transition_execution(doc)
		if execution and execution.workflow == config.workflow:
			status = config.status_updates.get(doc.get(config.field))
			if status:
				doc.status = status
	else:
		if doc.status != "Open" or cint(doc.docstatus) or staff.user_id != frappe.session.user:
			raise frappe.PermissionError
		if old and (old.status != "Open" or old.get(config.field) not in config.editable):
			frappe.throw(_("Use the workflow to revise leave dates."))
		if get_context(doc)["workflow"] != config.workflow:
			frappe.throw(_("Check the leave planning workflow and its selection order."))
	if transition and cint(doc.docstatus) and (doc.status != "Approved" or staff.user_id == frappe.session.user):
		raise frappe.PermissionError
	# A new draft has no approver task. HRMS sends an unconditional PWA alert on insert if set.
	needs_approver = doc.get(config.field) in config.decisions or cint(doc.docstatus)
	doc.leave_approver = staff.leave_approver if needs_approver else None
	doc.department = staff.department
	doc.follow_via_email = 0
	for key, value in (("custom_staff_number", staff.employee_number), ("custom_staff_position", staff.designation)):
		if doc.meta.has_field(key):
			doc.set(key, value)


def reconcile_pending():
	"""Offer the newly eligible decision even when nobody has edited the saved plan."""
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled

	if not is_engine_enabled():
		return
	for company in profiles():
		reconcile_company(company, policy(company))


def reconcile_company(company, config):
	from dinext_common.workflow_approval.engine import reconcile_source

	if not config.pending:
		return
	days = cint(frappe.db.get_value("Notification", config.reminder, "days_in_advance"))
	if days <= 0:
		return

	filters = {
		"company": company, "docstatus": 0, "status": "Open", config.field: config.pending,
		"from_date": ["<", add_days(getdate(), days)], "creation": [">=", config.start],
	}
	for name in frappe.get_all(DOCTYPE, filters=filters, pluck="name", order_by="name"):
		doc = frappe.get_doc(DOCTYPE, name, for_update=True)
		if doc.get(config.field) == config.pending and doc.status == "Open":
			reconcile_source(doc, apply_automatic=False)
