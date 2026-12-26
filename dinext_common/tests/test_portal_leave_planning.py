"""Portal integration with the installed Workflow engine and native HRMS records."""

from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate

from dinext_common.portal import leave, leave_setup, leave_upgrade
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

	def test_existing_open_records_are_protected_and_closed_history_is_untouched(self):
		old = frappe._dict(company="C", creation="2019-01-01", status="Approved")
		doc = frappe._dict(company="C", status="Approved", get_doc_before_save=lambda: old)
		with patch.object(leave, "policy", return_value=self.config), patch.object(
			frappe.db, "get_value", return_value=None,
		) as lookup:
			leave.validate(doc)
			lookup.assert_not_called()
			old.status = "Open"
			with self.assertRaises(frappe.ValidationError):
				leave.validate(doc)
			self.assertEqual(lookup.call_args.args[0], "Employee")

	def test_desk_projects_approver_only_for_saved_applicant_forms(self):
		doc = frappe._dict(
			employee="E", company="C", owner="staff", status="Open", custom_stage="Editing",
			name="L", creation="2019-01-01",
		)
		with (
			patch.object(leave, "policy", return_value=self.config),
			patch.object(frappe.db, "get_value", return_value="lead") as lookup,
			patch.object(frappe, "get_cached_value", return_value="Manager"),
			patch.dict(frappe.session, user="staff"),
		):
			for change in ({"owner": "peer"}, {"name": None}, {"custom_stage": "Legacy"},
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
			workflow="Leave Workflow",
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


class TestSiteLeavePlanning(FrappeTestCase):
	def test_only_revision_and_withdrawal_are_optional_destinations(self):
		states = leave_setup._states("Employee", "Approver")
		optional = {row["state"] for row in states if row["is_optional_state"]}
		self.assertEqual(optional, {"Leave Revision Requested", "Leave Withdrawn"})

		transitions = list(leave_setup._transitions(["Annual"], "Notice", "Employee", "Approver"))
		for stage in (leave_setup.PENDING, leave_setup.FINAL):
			required_roles = {
				row["allowed"] for row in transitions
				if row["state"] == stage and row["next_state"] not in optional
			}
			self.assertEqual(required_roles, {"Approver"})

	def test_planned_direct_and_revised_routes_have_one_final_decision(self):
		rows = list(leave_setup._transitions(["Annual"], "Notice", "Employee", "Approver"))
		final = "Leave Pending Approval"
		self.assertEqual({row["action"] for row in rows if row["next_state"] == final}, {
			"Confirm Leave Dates", "Request Unplanned Leave", "Request Final Approval",
		})
		self.assertCountEqual([row["action"] for row in rows if row["state"] == final], [
			"Approve and Submit Leave", "Return Leave for Revision", "Revise Leave Dates", "Withdraw Leave Request",
		])
		for row in rows:
			self.assertEqual(leave.recheck_applicant(row), row["allowed"] == "Employee")
			self.assertEqual(bool(row["custom_comment_is_required"]), row["action"] == "Return Leave for Revision")

	def test_upgrade_removes_only_generated_cutoffs(self):
		start = "2026-06-01 12:34:56"
		check = f"frappe.utils.get_datetime(doc.creation) >= frappe.utils.get_datetime({start!r})"
		scope = "doc.company == 'Example' and "
		status = "doc.status == 'Open'"
		activation = f"{scope}(not doc.creation or {check}) and {status}"
		reminder = f"{scope}(doc.stage == 'Agreed' and {status} and doc.creation and {check})"
		self.assertEqual(leave_upgrade._remove_cutoff(activation, start), scope + status)
		self.assertEqual(leave_upgrade._remove_cutoff(reminder, start), f"{scope}(doc.stage == 'Agreed' and {status})")
		self.assertEqual(leave_upgrade._remove_cutoff(activation, "other"), activation)
		self.assertEqual(leave_upgrade._remove_cutoff(status, start), status)

	def test_upgrade_preserves_custom_rules_and_saved_widget_filters(self):
		first, second = leave_upgrade._OLD_FINAL
		workflow = frappe.get_doc({
			"doctype": "Workflow", "states": [{"state": key} for key in (first, second)],
			"transitions": [
				{"state": "Draft", "next_state": second},
				{"state": first, "action": "Approve", "next_state": "Done", "allowed": "Manager"},
				{"state": second, "action": "Approve", "next_state": "Done", "allowed": "HR"},
			],
		})
		for index, row in enumerate(workflow.states):
			row.name = str(index)
		profile = dict(visible=["0", "1", "2"], decisions=["0", "1"], editable=["3"])
		self.assertFalse(leave_upgrade._combine_final(workflow, profile))
		workflow.transitions[-1].allowed = "Manager"
		with patch.object(frappe.db, "exists", return_value=True):
			self.assertTrue(leave_upgrade._combine_final(workflow, profile))
			self.assertFalse(leave_upgrade._combine_final(workflow, profile))
		self.assertEqual(profile, dict(visible=["0", "2"], decisions=["0"], editable=["3"], final="0"))
		self.assertEqual([(t.state, t.next_state) for t in workflow.transitions], [
			("Draft", leave_setup.FINAL), (leave_setup.FINAL, "Done"),
		])
		options = {"leave_states": ["Custom", second, first], "leave_types": ["Annual"]}
		for value in (frappe.as_json(options), options):
			widget = {"options": value}
			self.assertTrue(leave_upgrade._merge_filter(widget))
			self.assertFalse(leave_upgrade._merge_filter(widget))
			self.assertEqual(frappe.parse_json(widget["options"]), {
				"leave_states": ["Custom", leave_setup.FINAL], "leave_types": ["Annual"],
			})

	def test_new_companies_inherit_the_site_profile_without_overriding_an_exception(self):
		site = {"workflow": "Shared"}
		local = {"workflow": "Local"}
		configured = {leave.SITE: site, "Existing": local}
		self.assertIs(leave.profile_for("New company", configured), site)
		self.assertIs(leave.profile_for("Existing", configured), local)
		self.assertIsNone(leave.profile_for("Other", {"Existing": local}))
		self.assertIsNone(leave.profile_for(None, configured))

	def test_repeat_site_setup_keeps_edited_settings(self):
		config = {leave.SITE: {"workflow": "Customer workflow"}}
		with (
			patch.object(frappe, "only_for"),
			patch.object(leave_setup, "is_engine_enabled", return_value=True),
			patch.object(frappe, "get_installed_apps", return_value=["hrms"]),
			patch.object(leave, "profiles", return_value=config),
			patch.object(frappe.db, "set_global") as write,
		):
			self.assertEqual(leave_setup.configure_site(["New type"], notice_days=7), "Customer workflow")
			write.assert_not_called()
			with self.assertRaises(frappe.ValidationError):
				leave_setup.configure("", ["New type"])

	def test_scope_queries_are_disjoint_and_use_each_notice(self):
		configured = {leave.SITE: {"reminder": "Global"}, "C": {"reminder": "Local"}}
		with (
			patch("dinext_common.workflow_approval.lifecycle.is_engine_enabled", return_value=True),
			patch.object(leave, "profiles", return_value=configured),
			patch.object(leave, "_policy", side_effect=lambda row: frappe._dict(
				**row, field="stage", pending="Manager")),
			patch.object(frappe.db, "get_value", side_effect=[7, 14]),
			patch.object(frappe, "get_all", return_value=[]) as read,
		):
			leave.reconcile_pending()
		site, local = [call.kwargs["filters"] for call in read.call_args_list]
		self.assertNotIn("creation", site)
		self.assertNotIn("creation", local)
		self.assertEqual(site["company"], ["not in", ["C"]])
		self.assertEqual(local["company"], "C")
		self.assertEqual(site["from_date"], ["<", add_days(getdate(), 7)])
		self.assertEqual(local["from_date"], ["<", add_days(getdate(), 14)])

	def test_timeline_uses_actual_states_and_one_current_style_lookup(self):
		options = frappe._dict(filters={}, config=frappe._dict(field="custom_phase", decisions=["Review"]))
		now = getdate()
		periods = [frappe._dict(name=f"L{i}", employee="E", from_date=now, to_date=now, status="Open",
			custom_phase=state) for i, state in enumerate(["New label", "Review", "Extra"])]
		with (
			patch.object(data, "read", return_value=periods),
			patch.object(data, "employee_photos", return_value={}),
			patch("dinext_common.boot.workflow_state_styles", return_value={
				"New label": "Success", "Review": "Success",
			}) as styles,
		):
			row, = data.leave_rows({"E": frappe._dict(employee_name="Person")}, now, now, settings=options)
			styles.assert_called_once_with()
			self.assertEqual(
				[(period["workflow_state"], period["workflow_style"]) for period in row["periods"]],
				[("New label", "Success"), ("Review", "Success"), ("Extra", None)],
			)
			styles.return_value = {"Extra": "Info"}
			row, = data.leave_rows({"E": frappe._dict(employee_name="Person")}, now, now, settings=options)
			self.assertEqual(row["periods"][-1]["workflow_style"], "Info")
			self.assertIsNone(row["periods"][0]["workflow_style"])

	def test_approver_change_reconciles_only_open_decisions(self):
		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("HRMS")
		employee = frappe._dict(name="E", company="C", leave_approver="new",
			get_doc_before_save=lambda: True, has_value_changed=lambda field: field == "leave_approver")
		config = frappe._dict(decisions=["Review"], field="phase")
		saved = []
		doc = frappe._dict(docstatus=0, status="Open", phase="Review", leave_approver="old",
			db_set=lambda field, value: saved.append((field, value)))
		with (
			patch.object(leave, "policy", return_value=config),
			patch("dinext_common.workflow_approval.lifecycle.is_engine_enabled", return_value=True),
			patch.object(frappe.db, "get_value", return_value=1),
			patch("hrms.hr.utils.share_doc_with_approver") as share,
			patch.object(frappe, "get_all", return_value=["L"]) as read,
			patch.object(frappe, "get_doc", return_value=doc),
			patch("dinext_common.workflow_approval.engine.reconcile_source") as reconcile,
		):
			leave.refresh_approver(employee)
			self.assertEqual(read.call_args.kwargs["filters"]["phase"], ["in", ["Review"]])
			self.assertNotIn("creation", read.call_args.kwargs["filters"])
			self.assertEqual(saved, [("leave_approver", "new")])
			share.assert_called_once_with(doc, "new")
			reconcile.assert_called_once_with(doc, apply_automatic=False)
			doc.docstatus = 1
			leave.refresh_approver(employee)
			self.assertEqual(reconcile.call_count, 1)

	def test_notice_change_refreshes_only_affected_drafts_revisions_and_pending_plans(self):
		doc = frappe._dict(name="Site notice", document_type=leave.DOCTYPE, days_in_advance=7,
			get_doc_before_save=lambda: frappe._dict(days_in_advance=14))
		config = frappe._dict(editable=["Draft", "Changes"], pending="Review", field="phase")
		profiles = {leave.SITE: {"reminder": doc.name}, "Other company": {"reminder": "Other reminder"}}
		with (
			patch("dinext_common.workflow_approval.lifecycle.is_engine_enabled", return_value=True),
			patch.object(leave, "profiles", return_value=profiles),
			patch.object(leave, "_policy", return_value=config),
			patch.object(frappe, "get_all", return_value=[]) as read,
		):
			leave.refresh_notice_period(doc)
			self.assertEqual(read.call_count, 1)
			filters = read.call_args.kwargs["filters"]
			self.assertEqual(filters["company"], ["not in", ["Other company"]])
			self.assertEqual(filters["phase"], ["in", ["Draft", "Changes", "Review"]])
			self.assertEqual(filters["from_date"], ["between", [add_days(getdate(), 7), add_days(getdate(), 13)]])
			doc.days_in_advance = 14
			leave.refresh_notice_period(doc)
			self.assertEqual(read.call_count, 1)
