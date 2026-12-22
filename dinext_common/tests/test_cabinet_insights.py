from datetime import date, datetime
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.portal import employee_events
from dinext_common.portal.cabinets import insights, widgets
from dinext_common.portal.cabinets.registry import TEAM, provider


class TestCabinetInsights(FrappeTestCase):
	def test_signed_weekly_energy_ignores_future_and_respects_month_start(self):
		rows = [
			frappe._dict(creation=date(2026, 8, 31), points=15),
			frappe._dict(creation=date(2026, 9, 1), points=-3),
			frappe._dict(creation=date(2026, 9, 7), points=10),
			frappe._dict(creation=date(2026, 9, 9), points=55),
		]
		self.assertEqual(insights.point_series(rows, date(2026, 9, 8), 2), ([12, 10], 7))

	def test_disabled_points_hide_optional_widgets(self):
		with (
			patch.object(insights, "actor", return_value=frappe._dict(name="EMP")),
			patch(
				"frappe.social.doctype.energy_point_settings.energy_point_settings.is_energy_point_enabled",
				return_value=False,
			),
		):
			self.assertIsNone(insights.energy("My Cabinet", {}))
			self.assertIsNone(insights.achievements("My Cabinet", {}))

	def test_queue_deduplicates_documents_while_retaining_hrms_name_and_deadline(self):
		now = datetime(2026, 9, 9)
		task = frappe._dict(
			reference_doctype="Leave Application",
			reference_name="LEAVE",
			creation=now,
			deadline_due_at=datetime(2026, 9, 8),
			status="Working",
		)
		leave = frappe._dict(name="LEAVE", creation=now, employee_name="Employee", employee="EMP")
		rows = insights.unique_decisions([task, task], [leave], now, "UTC")
		self.assertEqual(len(rows), 1)
		self.assertTrue(rows[0]["overdue"])
		self.assertEqual(rows[0]["employee"], "EMP")

	def test_absence_approvals_narrow_the_workflow_queue_and_keep_the_hrms_assignee(self):
		with (
			patch.object(insights, "actor", return_value=frappe._dict(name="EMP")),
			patch(
				"dinext_common.dinext_dashboard.providers.access.HubAccess.card_route",
				return_value="/app/my-approvals",
			),
			patch.object(insights, "get_personal_queue", return_value=[]) as workflow,
			patch.object(insights.data, "read", return_value=[]) as read,
		):
			insights.decisions(TEAM, {"leave_only": 1})
			self.assertEqual(workflow.call_args.kwargs["filters"], {"reference_doctype": "Leave Application"})
			self.assertEqual(read.call_args.args[0], "Leave Application")
			self.assertEqual(read.call_args.args[2]["leave_approver"], frappe.session.user)
			insights.decisions(TEAM, {})
			self.assertIsNone(workflow.call_args.kwargs["filters"])

	def test_team_events_intersect_directory_scope_before_loading_dates(self):
		with (
			patch.object(widgets, "actor", return_value=frappe._dict(name="viewer")),
			patch.object(widgets, "team", return_value={"child": frappe._dict()}),
		):
			self.assertEqual(employee_events.team_scope(TEAM), {"child"})
			self.assertIsNone(employee_events.team_scope("My Company"))


	def test_team_overview_groups_leave_under_each_employee(self):
		today = date(2026, 12, 10)
		members = {
			"A": frappe._dict(name="A", employee_name="Available"),
			"B": frappe._dict(name="B", employee_name="Scheduled", company_email="scheduled@example.invalid"),
			"C": frappe._dict(name="C", employee_name="On leave"),
		}
		leaves = [
			frappe._dict(name="L1", employee="C", from_date=today, to_date=today, half_day=0),
			frappe._dict(name="L2", employee="C", from_date=today, to_date=today, half_day=1),
			frappe._dict(name="L3", employee="B", from_date=date(2026, 12, 11), to_date=date(2026, 12, 12), half_day=0),
		]
		with (
			patch.object(insights, "actor", return_value=frappe._dict(name="manager")),
			patch.object(insights, "team", return_value=members),
			patch.object(insights, "getdate", side_effect=lambda value=None: value or today),
			patch.object(insights, "return_date", return_value=date(2026, 12, 11)),
			patch.object(insights.data, "read", side_effect=[leaves, list(members.values())]) as read,
			patch.object(insights.data, "employee_photos", return_value={"C": "/files/portrait.png"}),
			patch("frappe.has_permission", return_value=True),
			patch("dinext_common.dinext_dashboard.providers.access.HubAccess.card_route", return_value="/app/dinext-org-chart"),
		):
			result = insights.team_overview(TEAM, {"items": 2, "days": 7})
		leave_query = read.call_args_list[0].args[2]
		self.assertEqual(leave_query["status"], "Approved")
		self.assertEqual(leave_query["employee"], ["in", ["A", "B", "C"]])
		self.assertEqual(leave_query["from_date"], ["<=", date(2026, 12, 16)])
		self.assertEqual((result["count"], result["today"]), (3, 1))
		self.assertEqual([row["label"] for row in result["items"]], ["On leave", "Scheduled"])
		self.assertEqual(len(result["items"][0]["leaves"]), 2)
		self.assertEqual(result["items"][0]["photo"], "/files/portrait.png")
		self.assertEqual(result["items"][1]["detail"], "scheduled@example.invalid")

	def test_team_widget_upgrade_retains_layout_settings_and_leave_window(self):
		import json

		from dinext_common.portal.cabinets.merge_team_widgets import upgrade_widgets

		layout = {
			"team-directory": {"title": "My roster", "w": 8, "options": '{"items": 4}'},
			"team-today": {"w": 4, "options": '{"days": 14}'},
			"user-team-summary": {"kind": "portal_team_today", "w": 4, "options": '{"days": 21}'},
			"team-feedback": {"x": 5},
		}
		updated = upgrade_widgets(TEAM, layout)
		self.assertNotIn("team-today", updated)
		self.assertEqual(updated["team-directory"]["title"], "My roster")
		self.assertEqual(updated["team-directory"]["w"], 8)
		self.assertEqual(json.loads(updated["team-directory"]["options"]), {"items": 4, "days": 14})
		self.assertEqual(updated["user-team-summary"]["kind"], "portal_team_directory")
		self.assertEqual(updated["team-feedback"], {"x": 5})
		self.assertEqual(upgrade_widgets(TEAM, updated), updated)

	def test_leave_period_remains_configurable(self):
		import json

		timeline = next(row for row in provider()["pages"][TEAM]["widgets"] if row["id"] == "team-leave")
		self.assertEqual(json.loads(timeline["options"])["range"], "weeks")

	def test_energy_uses_profile_balance_and_scoped_history(self):
		with (
			patch.object(insights, "actor", return_value=frappe._dict(name="EMP")),
			patch(
				"frappe.social.doctype.energy_point_settings.energy_point_settings.is_energy_point_enabled",
				return_value=True,
			),
			patch(
				"frappe.social.doctype.energy_point_log.energy_point_log.get_energy_points",
				return_value={"energy_points": 97},
			) as balance,
			patch.object(insights, "getdate", return_value=date(2026, 12, 10)),
			patch("frappe.has_permission", return_value=True),
			patch.object(
				insights.data, "read", return_value=[frappe._dict(creation=date(2026, 12, 9), points=-3)]
			) as read,
		):
			result = insights.energy("My Cabinet", {"weeks": 3})
		balance.assert_called_once_with(frappe.session.user)
		self.assertEqual(read.call_args.args[2]["user"], frappe.session.user)
		self.assertEqual(result["link"]["parts"], ["user-profile", frappe.session.user])
		self.assertEqual((result["balance"], result["month"], result["series"]), (97, -3, [0, 0, -3]))

	def test_return_date_skips_holidays_and_adjacent_absences(self):
		leave = frappe._dict(employee="EMP", from_date=date(2026, 12, 23), to_date=date(2026, 12, 24))
		with (
			patch(
				"erpnext.setup.doctype.employee.employee.get_holiday_list_for_employee", return_value="List"
			) as calendar,
			patch("frappe.get_cached_value", return_value=date(2026, 12, 31)),
			patch("frappe.get_all", return_value=[date(2026, 12, 22)]),
		):
			self.assertEqual(insights.return_date("EMP", date(2026, 12, 21), [leave]), date(2026, 12, 25))
			calendar.return_value = None
			self.assertIsNone(insights.return_date("EMP", date(2026, 12, 21), [leave]))

	def test_personal_calendar_uses_the_session_and_record_permissions(self):
		from dinext_common.portal import company_workspace as calendar

		start = datetime(2026, 12, 15, 10)
		with (
			patch.object(calendar, "now_datetime", return_value=start),
			patch("frappe.has_permission", return_value=True),
			patch.object(calendar, "readable_fields", return_value={"subject", "starts_on", "all_day"}),
			patch.object(
				calendar,
				"get_events",
				return_value=[frappe._dict(name=name, starts_on=start) for name in ("a", "b")],
			) as events,
			patch.object(
				calendar, "eligible_record", side_effect=[None, frappe._dict(name="b", subject="Meeting")]
			),
		):
			result = calendar.my_events("My Cabinet", {})
		self.assertEqual([item["event"] for item in result["items"]], ["b"])
		self.assertEqual(events.call_args.kwargs, {"filters": {"status": "Open"}})

	def test_training_link_omits_inaccessible_parent_names(self):
		with (
			patch.object(insights, "actor", return_value=frappe._dict(name="EMP")),
			patch.object(insights, "team", return_value={"child": frappe._dict()}),
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_all", return_value=[frappe._dict(parent=key) for key in ["open", "hidden"]]),
			patch.object(
				insights.data, "read", return_value=[frappe._dict(name=key) for key in ["open", "hidden"]]
			),
			patch("frappe.has_permission", side_effect=lambda *args, doc=None: doc != "hidden"),
		):
			result = insights.team_training(TEAM, {})
		self.assertEqual(result["links"][0]["filters"]["name"], ["in", ["open"]])
		self.assertNotIn("hidden", str(result))
