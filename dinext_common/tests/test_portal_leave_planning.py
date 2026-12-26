"""Portal integration with the installed Workflow engine and native HRMS records."""

from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate

from dinext_common.portal import leave, leave_setup
from dinext_common.portal.cabinets import absences, data, widgets
from dinext_common.portal.cabinets.registry import provider


class TestLeaveWidgets(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self.employee = frappe._dict(name="E", company="C")
		self.config = frappe._dict(
			field="custom_stage", states=["Editing", "Agreed", "Sent", "Posted"],
			visible=["Agreed", "Sent", "Posted"], decisions=["Sent"],
		)

	def test_saved_type_and_renamed_workflow_states(self):
		with patch.object(leave, "policy", return_value=self.config):
			default = absences.settings("C", {"leave_type": "Annual"})
			self.assertEqual(default.filters["leave_type"], ["in", ["Annual"]])
			self.assertEqual(default.filters["custom_stage"], ["not in", ["Editing"]])
			selected = absences.settings("C", {
				"leave_types": ["Annual", "Study", "Annual"], "leave_states": ["Agreed", "Sent"],
			})
			self.assertEqual(selected.filters["custom_stage"], ["in", ["Agreed", "Sent"]])
			self.assertEqual(selected.types, ["Annual", "Study"])
			self.assertFalse(absences.settings("C", {"leave_type": "Annual", "leave_types": []}).types)
			with self.assertRaises(frappe.ValidationError):
				absences.settings("C", {"leave_states": "untrusted"})

	def test_personal_balance_uses_the_date_and_only_filters_allocations_by_type(self):
		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("HRMS")
		future = getdate().year + 1
		allocations = {"Annual": {"remaining_leaves": 15.5}, "Study": {"remaining_leaves": 10}}
		with (
			patch.object(widgets, "actor", return_value=self.employee),
			patch.object(leave, "policy", return_value=self.config),
			patch("hrms.hr.doctype.leave_application.leave_application.get_leave_details",
				return_value={"leave_allocation": allocations}) as details,
			patch.object(data, "read", return_value=[]) as applications,
			patch.object(absences, "authorized_report", return_value=True),
			patch.object(widgets.HubAccess, "card_route", return_value="/app/query-report"),
			patch.object(frappe, "has_permission", return_value=True),
		):
			result = widgets.leave_balance("My Cabinet", {
				"year": future, "leave_types": ["Annual"], "leave_states": ["Editing"],
			})
			details.assert_called_once_with("E", date(future, 1, 1))
			self.assertEqual([row["days"] for row in result["balances"]], [15.5])
			self.assertEqual(result["balance_link"]["filters"], {
				"employee": "E", "company": "C", "date": f"{future}-01-01",
			})
			self.assertEqual(result["links"][0]["filters"], {"employee": "E"})
			calendar = result["schedule_link"]
			self.assertEqual(calendar["parts"], ["List", leave.DOCTYPE, "Calendar", "default"])
			self.assertEqual(calendar["filters"]["employee"], "E")
			self.assertEqual(calendar["filters"]["custom_stage"], ["in", ["Editing"]])
			self.assertEqual(calendar["filters"], {
				k: v for k, v in applications.call_args.args[2].items() if k != "from_date"
			})

	def test_team_report_does_not_inherit_personal_filters_or_elevate_access(self):
		with (
			patch.object(widgets, "actor", return_value=self.employee),
			patch.object(widgets, "team", return_value={"EMP": {}}),
			patch.object(leave, "policy", return_value=self.config),
			patch.object(data, "leave_rows", return_value=[]),
			patch.object(absences, "authorized_report", return_value=True) as allowed,
			patch.object(widgets.HubAccess, "card_route", return_value="/app/query-report"),
		):
			self.assertEqual(widgets.team_leave("", {})["balance_link"]["filters"], {"company": "C"})
			allowed.return_value = None
			self.assertIsNone(widgets.team_leave("", {})["balance_link"])
			with self.assertRaises(frappe.PermissionError):
				absences.report_metadata()

	def test_calendar_excludes_unselected_department_events_and_preserves_holidays(self):
		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("HRMS")
		criteria = [[leave.DOCTYPE, "employee", "=", "E", False]]
		events = [
			{"name": "L1", "doctype": leave.DOCTYPE, "title": "Person"},
			{"name": "L2", "doctype": leave.DOCTYPE, "title": "Other"},
			{"name": "L1", "doctype": leave.DOCTYPE, "title": "Duplicate"},
			{"name": "Holiday", "doctype": "Holiday", "title": "Holiday"},
		]
		with (
			patch("hrms.hr.doctype.leave_application.leave_application.get_events", return_value=events),
			patch.object(leave, "policy", return_value=self.config),
			patch.object(frappe, "get_list", return_value=[frappe._dict(name="L1", custom_stage="Agreed")]) as read,
		):
			result = absences.get_events("2027-01-01", "2027-01-31", frappe.as_json(criteria))
			self.assertEqual([item["name"] for item in result], ["L1", "Holiday"])
			self.assertIn("Agreed", result[0]["title"])
			query = next(call for call in read.call_args_list if call.args and call.args[0] == leave.DOCTYPE)
			self.assertEqual(query.kwargs["filters"][0], criteria[0][:4])

	def test_two_widgets_share_selectors(self):
		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("HRMS")
		config = provider()
		widgets_by_kind = config["types"]
		for kind in ("portal_team_leave", "portal_balance"):
			fields = {field["fieldname"]: field for field in widgets_by_kind[kind]["fields"]}
			for key in ("leave_types", "leave_states"):
				self.assertEqual(fields[key]["fieldtype"], "MultiSelectList")
			self.assertEqual(fields["calendar_view"]["options"], "Calendar View")
			self.assertEqual(fields["leave_types"]["legacy_option"], "leave_type")

	def test_site_cutover_and_preexisting_records(self):
		old = frappe._dict(company="C", creation="2026-01-01")
		self.config.start = frappe.utils.get_datetime("2026-01-02")
		doc = frappe._dict(company="C", get_doc_before_save=lambda: old)
		with patch.object(leave, "policy", return_value=self.config):
			leave.validate(doc)

	def test_desk_projects_approver_only_for_applicants_in_the_new_workflow(self):
		self.config.start = frappe.utils.get_datetime("2026-01-02")
		doc = frappe._dict(
			employee="E", company="C", owner="staff", status="Open", custom_stage="Editing",
			creation="2026-01-03",
		)
		with (
			patch.object(leave, "policy", return_value=self.config),
			patch.object(frappe.db, "get_value", return_value="lead") as lookup,
			patch.object(frappe, "get_cached_value", return_value="Manager"),
			patch.dict(frappe.session, user="staff"),
		):
			for change in ({"owner": "peer"}, {"creation": "2026-01-01"}, {"custom_stage": "Legacy"},
					{"status": "Cancelled"}, {"leave_approver": "existing"}):
				leave.load_applicant_approver(frappe._dict({**doc, **change}))
			lookup.assert_not_called()
			leave.load_applicant_approver(doc)
			lookup.assert_called_once_with("Employee", {
				"name": "E", "company": "C", "user_id": "staff", "status": "Active",
			}, "leave_approver")
			self.assertEqual((doc.leave_approver, doc.leave_approver_name), ("lead", "Manager"))

	def test_protected_status_only_comes_from_the_authorized_decision(self):
		from dinext_common.workflow_approval.scenarios import compat

		self.config.update(
			workflow="Leave Workflow", start=frappe.utils.get_datetime("2026-01-01"),
			status_updates={"Employee Withdrew": "Cancelled"}, editable=["Editing"],
		)
		old = frappe._dict(
			company="C", employee="E", creation="2026-01-02", custom_stage="Sent",
			owner="staff", status="Open", leave_type="Annual",
		)
		doc = frappe._dict(old)
		doc.update(
			get_doc_before_save=lambda: old, docstatus=0, custom_stage="Employee Withdrew",
			meta=frappe._dict(has_field=lambda key: False),
		)
		staff = frappe._dict(company="C", user_id="staff", leave_approver="lead", status="Active")
		with (
			patch.dict(frappe.session, user="staff"),
			patch.object(leave, "policy", return_value=self.config),
			patch.object(frappe.db, "get_value", side_effect=lambda dt, *a, **kw: staff if dt == "Employee" else 1),
			patch.object(compat, "is_authorized_finalization", return_value=False) as authorized,
			patch.object(compat, "transition_execution", return_value=frappe._dict(workflow="Leave Workflow")),
		):
			with self.assertRaises(frappe.ValidationError):
				leave.validate(doc)
			self.assertEqual(doc.status, "Open")
			authorized.return_value = True
			leave.validate(doc)
			self.assertEqual(doc.status, "Cancelled")

	def test_reminder_uses_applicant_language_at_delivery(self):
		doc = frappe._dict(owner="applicant")

		def lookup(doctype, name, field):
			self.assertEqual((doctype, name, field), ("User", doc.owner, "language"))
			return language

		context = {"doc": doc, "frappe": {"db": {"get_value": lookup}}}
		for language in ("en", "ru"):
			for template, source in (
				(leave_setup.REMINDER_TITLE, "Confirm leave dates"),
				(leave_setup.REMINDER_BODY, "Confirm your planned leave dates in the application."),
			):
				expected = frappe._(source, lang=language)
				self.assertEqual(frappe.render_template(template, context), expected)

	def test_conditions_use_the_site_date_and_notice_setting(self):
		from frappe.model.workflow import is_transition_condition_satisfied

		def transitions(days, horizon, source, who, kind="Annual"):
			doc = frappe._dict(
				leave_type=kind, from_date=add_days(getdate(), days), owner="staff", leave_approver="lead",
			)
			def lookup(dt, *args, **kwargs):
				return horizon if dt == "Notification" else "lead"

			with patch.object(frappe.db, "get_value", side_effect=lookup), patch.dict(frappe.session, user=who):
				return {
					t["action"] for t in leave_setup._transitions(["Annual"], "Notice", "Employee", "Approver")
					if t["state"] == source and is_transition_condition_satisfied(frappe._dict(t), frappe._dict(as_dict=lambda: doc))
				}

		self.assertIn("Request Leave Plan Approval", transitions(14, 14, leave_setup.DRAFT, "staff"))
		self.assertNotIn("Request Leave Plan Approval", transitions(13, 14, leave_setup.DRAFT, "staff"))
		self.assertNotIn("Request Leave Plan Approval", transitions(60, 14, leave_setup.DRAFT, "staff", "Other"))
		for days, horizon, action in ((14, 14, "Approve Leave Plan"), (13, 14, "Approve and Submit Leave"),
				(13, 10, "Approve Leave Plan")):
			self.assertEqual(transitions(days, horizon, leave_setup.PENDING, "lead"),
				{action, "Return Leave for Revision"})
		self.assertIn("Request Final Approval", transitions(30, 14, leave_setup.REVISION, "staff"))
		self.assertIn("Confirm Leave Dates", transitions(4, 14, leave_setup.AGREED, "staff"))
