from datetime import date, datetime
from unittest import TestCase
from unittest.mock import Mock, patch

from dinext_common.workflow_approval.deadlines import report


class TestWorkflowDeadlineReport(TestCase):
	def setUp(self):
		due = date(2026, 11, 22)
		self.rows = [
			dict(approver="approver-a", workflow_state="Review", discipline_status="On Time", due_date=due),
			dict(approver="approver-a", workflow_state="Review", discipline_status="Overdue", due_date=due),
			dict(approver="approver-b", workflow_state="Review", discipline_status="Overdue", due_date=due),
		]
		for name, value in (
			(
				"metrics",
				Mock(return_value=dict(rows=self.rows, all_rows=self.rows, on_time_percent=100 / 3,
					open_overdue=2, completed_late=0, errors=0)),
			),
			("full_name", str),
			("display_deadline_error", str),
			("_", str),
		):
			patcher = patch.object(report, name, value)
			patcher.start()
			self.addCleanup(patcher.stop)

	def test_report_uses_first_nonempty_group_for_each_authorized_approver(self):
		first = Mock(return_value={"approver-a": "Team A", "approver-b": "", "hidden-user": "Hidden Group"})
		second = Mock(return_value={"approver-a": "Different Group", "approver-b": "Team B"})
		with (
			patch.object(report.frappe, "get_hooks", return_value=["first", "second"]) as hooks,
			patch.object(report.frappe, "get_attr", side_effect={"first": first, "second": second}.__getitem__),
			patch.object(report.frappe, "db", Mock(exists=Mock(return_value=False))),
		):
			_, grouped, _, _, summary = report.execute({"group_by": "user_group"})

		hooks.assert_called_once_with("workflow_approval_approver_group_providers")
		first.assert_called_once_with(("approver-a", "approver-b"))
		second.assert_called_once_with(("approver-a", "approver-b"))
		self.assertEqual(
			[(row["group"], row["count"], row["overdue"]) for row in grouped],
			[("Team A", 2, 1), ("Team B", 1, 1)],
		)
		self.assertEqual(summary[0]["value"], 100 / 3)

	def test_report_works_without_a_group_provider(self):
		with (
			patch.object(report.frappe, "get_hooks", return_value=[]),
			patch.object(report.frappe, "db", Mock(exists=Mock(return_value=False))) as db,
		):
			columns, rows, _, _, _ = report.execute()
		self.assertEqual([row["user_group"] for row in rows], [None, None, None])
		db.exists.assert_not_called()
		column_types = {col["fieldname"]: col["fieldtype"] for col in columns}
		self.assertEqual(column_types["reference_doctype"], "Data")
		self.assertEqual(column_types["workflow"], "Data")
		self.assertEqual(column_types["user_group"], "Data")
		self.assertEqual(column_types["reference_name"], "Dynamic Link")


class TestWorkflowDeadlineReportResultFilter(TestCase):
	def test_result_filters_details_weekly_trend_and_cards(self):
		rows = [
			dict(
				name=name,
				deadline_assignment_id=name,
				status=status,
				deadline_due_at=due_at,
				completed_at=completed_at,
				deadline_error=error,
				workflow_state="Review",
				approver=None,
			)
			for name, status, due_at, completed_at, error in (
				("On Time", "Completed", "2026-11-12", "2026-11-11", None),
				("Completed Late", "Completed", "2026-11-12", "2026-11-13", None),
				("Overdue", "Working", "2026-11-19", None, None),
				("Older overdue", "Working", "2026-10-31", None, None),
				("Error", "Working", None, None, "Synthetic error"),
				("Unknown", "Working", None, None, None),
			)
		]
		period = {"from_date": "2026-11-01", "to_date": "2026-11-30"}
		for selection, weeks, percentages, totals in (
			("On Time", ["2026-11-09"], [100.0], [100.0, 0, 0, 0]),
			("Completed Late", ["2026-11-09"], [0.0], [0.0, 0, 1, 0]),
			("Overdue", ["2026-11-16"], [0.0], [0.0, 2, 0, 0]),
			("Error", [], [], ["No observations", 0, 0, 1]),
		):
			with (
				self.subTest(selection=selection),
				patch("dinext_common.workflow_approval.deadlines.discipline.visible_rows", return_value=rows),
				patch("dinext_common.workflow_approval.deadlines.discipline.required_target_task_names",
					return_value={row["name"] for row in rows}),
				patch("frappe.utils.now_datetime", return_value=datetime(2026, 11, 25)),
				patch("frappe.utils.get_system_timezone", return_value="UTC"),
				patch.object(report, "_", str),
				patch.object(report, "full_name", str),
			):
				_, details, _, chart, summary = report.execute({**period, "result": selection})

				self.assertEqual([row["name"] for row in details], [selection])
				self.assertEqual(chart["data"]["labels"], weeks)
				self.assertEqual(chart["data"]["datasets"][0]["values"], percentages)
				self.assertEqual([item["value"] for item in summary], totals)

	def test_optional_transition_filter_precedes_deadline_deduplication(self):
		from dinext_common.workflow_approval.deadlines import discipline

		rows = [
			dict(name="required", workflow="W", deadline_assignment_id="same",
				status="Working", deadline_due_at="2026-11-19", workflow_state="Review"),
			dict(name="optional", workflow="W", deadline_assignment_id="same",
				status="Completed", deadline_due_at="2026-11-19", completed_at="2026-11-18",
				workflow_state="Review"),
		]
		period = {"from_date": "2026-11-01", "to_date": "2026-11-30"}
		with (
			patch.object(discipline, "visible_rows", return_value=rows),
			patch.object(discipline.frappe, "get_all", side_effect=[
				[discipline.frappe._dict(parent="W", state="Required")],
				[discipline.frappe._dict(parent="required", next_state="Required")],
			]),
			patch("frappe.utils.now_datetime", return_value=datetime(2026, 11, 25)),
			patch("frappe.utils.get_system_timezone", return_value="UTC"),
		):
			required = discipline.metrics(period)
			all_tasks = discipline.metrics({**period, "include_optional_transitions": "1"})

		self.assertEqual([row["name"] for row in required["rows"]], ["required"])
		self.assertEqual(required["open_overdue"], 1)
		self.assertEqual([row["name"] for row in all_tasks["rows"]], ["optional"])
		self.assertEqual(all_tasks["on_time"], 1)
