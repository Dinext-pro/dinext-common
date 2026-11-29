"""Read the process diagram by source permission and process identity."""

from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from frappe.utils import get_datetime

from dinext_common.workflow_approval import diagram, permissions
from dinext_common.workflow_approval.scenarios import service


NOW = get_datetime("2026-11-28 12:00:00")
CREATION = get_datetime("2026-11-20 12:00:00")


def source(name="DOC", doctype="Example Doc"):
	return frappe._dict(doctype=doctype, name=name, creation=CREATION, check_permission=Mock())


def process(document, name="process", state="Review", entered=None, workflow="Example Flow"):
	return frappe._dict(
		name=name, source_key=service.source_key(document), reference_doctype=document.doctype,
		reference_name=document.name, source_created_at=document.creation, workflow=workflow,
		initial_state="Editing", current_state=state, status="Running", entered_states=entered,
	)


def definition():
	states = ["Editing", "Review", "Approved", "Rejected", "Correction"]
	edges = [
		("Editing", "Review"), ("Review", "Approved"), ("Review", "Rejected"),
		("Review", "Correction"), ("Review", "Editing"), ("Correction", "Review"),
	]
	return frappe._dict(
		name="Example Flow",
		states=[frappe._dict(state=state, is_optional_state=int(state in {"Editing", "Correction"}))
			for state in states],
		transitions=[frappe._dict(state=start, next_state=end) for start, end in edges],
	)


def task(target, name, **updates):
	row = frappe._dict(
		name=name, workflow_process=target.name, workflow=target.workflow,
		reference_doctype=target.reference_doctype, reference_name=target.reference_name,
		source_created_at=target.source_created_at, workflow_state="Review", approval_round_id="round",
		status="Working", round_status="Open", creation=NOW, approver="reviewer@example.com",
	)
	row.update(updates)
	return row


class TestWorkflowDiagram(TestCase):
	def setUp(self):
		self.document = source()
		self.process = process(self.document)
		self.definition = definition()
		self.tasks = []
		self.state_metadata = {}
		self.enterContext(patch.object(frappe, "local", frappe._dict(flags=frappe._dict(in_test=False))))
		self.enterContext(patch.object(frappe, "flags", frappe._dict()))
		self.enterContext(patch.object(diagram, "_enabled", return_value=True))
		self.enterContext(patch.object(diagram, "_form_references", return_value=None))
		self.enterContext(patch.object(diagram.frappe, "get_doc", return_value=self.document))
		self.enterContext(patch.object(diagram.frappe, "get_cached_doc", return_value=self.definition))
		self.enterContext(patch.object(diagram.frappe, "has_permission", return_value=False))
		self.monitorable = self.enterContext(patch.object(
			permissions, "get_monitorable_workflows", return_value=[self.definition.name],
		))
		self.enterContext(patch.object(diagram.frappe, "get_all", side_effect=self.read_table))
		self.enterContext(patch.object(diagram, "now_datetime", return_value=NOW))
		self.enterContext(patch.object(diagram, "get_system_timezone", return_value="Europe/Moscow"))
		self.enterContext(patch.object(diagram.localization, "state_name", side_effect=lambda workflow, state: state))
		self.enterContext(patch.object(diagram.localization, "action_name", side_effect=lambda workflow, action: action))

	def read_table(self, doctype, **kwargs):
		if doctype == service.CONTEXT:
			return [frappe._dict(name=self.process.source_key, active_process=self.process.name)]
		if doctype == service.PROCESS:
			return [self.process]
		if doctype == "Workflow Task":
			return self.tasks
		if doctype == "Workflow State":
			return [tuple(self.state_metadata[name].get(field) for field in kwargs["fields"])
				for name in kwargs["filters"]["name"][1] if name in self.state_metadata]
		if doctype == "User":
			return [("reviewer@example.com", "Review User")]
		return []

	def diagram(self):
		return diagram.get_workflow_diagram(self.document.doctype, self.document.name)["routes"][0]

	def test_public_preview_uses_the_pinned_workflow_and_stacks_alternatives(self):
		self.monitorable.return_value = []
		route = self.diagram()
		self.document.check_permission.assert_called_once_with("read")
		self.assertFalse(route.get("can_monitor"))
		self.assertNotIn("settings", route)
		self.assertNotIn(self.definition.name, str(route))
		nodes = {node["state"]: node for node in route["nodes"]}
		self.assertEqual(list(nodes), ["Editing", "Review", "Approved", "Rejected"])
		self.assertEqual(nodes["Approved"]["column"], nodes["Rejected"]["column"])
		self.assertEqual(nodes["Review"]["current"], 1)
		diagram.frappe.get_cached_doc.assert_called_once_with("Workflow", self.process.workflow)

	def test_visible_states_include_configured_icon_styles(self):
		self.state_metadata = {
			"Review": {"name": "Review", "icon": "star", "style": "Warning"},
			"Approved": {"name": "Approved", "icon": "file", "style": "Success"},
			"Editing": {"name": "Editing", "style": "Info"},
		}
		nodes = {node["state"]: node for node in self.diagram()["nodes"]}
		self.assertEqual(nodes["Review"]["icon"], "star")
		self.assertEqual(nodes["Review"].get("style"), "Warning")
		self.assertEqual(nodes["Approved"].get("style"), "Success")
		self.assertIsNone(nodes["Rejected"].get("style"))
		self.assertEqual(nodes["Editing"].get("style"), "Info")

	def test_confirmed_branch_survives_return_and_a_losing_vote_does_not_open_it(self):
		self.tasks.append(task(self.process, "vote", status="Completed", next_state="Correction"))
		self.assertNotIn("Correction", [node["state"] for node in self.diagram()["nodes"]])
		self.process.current_state = "Correction"
		nodes = {node["state"]: node for node in self.diagram()["nodes"]}
		self.assertEqual(nodes["Correction"]["current"], 1)
		self.process.current_state = "Review"
		self.process.entered_states = '["Correction"]'
		nodes = {node["state"]: node for node in self.diagram()["nodes"]}
		self.assertEqual(nodes["Correction"]["current"], 0)
		self.assertTrue(nodes["Correction"]["visited"])
		self.process.entered_states = None
		self.tasks.append(task(self.process, "older-round", workflow_state="Correction", round_status="Transitioned"))
		self.assertIn("Correction", [node["state"] for node in self.diagram()["nodes"]])

	def test_optional_start_remains_visible_without_transition_history(self):
		for status, current, marker in (("Prepared", "Editing", 1), ("Running", "Review", 0)):
			with self.subTest(status=status):
				self.process.status = status
				self.process.current_state = current
				route = self.diagram()
				nodes = {node["state"]: node for node in route["nodes"]}
				self.assertIn("Editing", nodes)
				self.assertEqual(nodes["Editing"]["current"], marker)
				self.assertTrue(nodes["Editing"]["visited"])
				self.assertFalse(route["hidden_current"])
				self.assertNotIn("Correction", nodes)
				self.assertIn({"from": "Editing", "to": "Review", "indirect": False}, route["edges"])

	def test_history_is_newest_first_with_separate_work_and_complete_round_pages(self):
		self.tasks.extend([
			task(self.process, "waiting", status="Working", deadline_due_at="2026-11-28 11:00:00"),
			task(self.process, "vote", status="Completed", deadline_due_at=NOW, completed_at=NOW),
			task(self.process, "late", status="Completed", deadline_due_at="2026-11-28 11:59:00", completed_at=NOW),
			task(self.process, "automatic", status="Completed", completion_source="Automatic Unchanged"),
			task(self.process, "cancelled", status="Cancelled"),
		])
		for number in range(27):
			self.tasks.append(task(
				self.process, f"old-{number:02}", approval_round_id=f"old-{number:02}", status="Completed",
				round_status="Cancelled", creation="2026-11-24 12:00:00",
			))
		route = self.diagram()
		node = next(node for node in route["nodes"] if node["state"] == "Review")
		self.assertEqual(node["segments"], dict(on_time=1, late=1, overdue=1, waiting=0, completed=1))
		details = diagram.get_workflow_state_details("Example Doc", "DOC", route["key"], "Review")
		self.assertEqual([item["assignee"] for item in details["tasks"]], ["Review User"])
		self.assertEqual(len(details["rounds"]), 25)
		self.assertEqual(details["rounds"][0]["status"], "Open")
		self.assertEqual(len(details["rounds"][0]["votes"]), 4)
		older = diagram.get_workflow_state_details(
			"Example Doc", "DOC", route["key"], "Review", details["cursor"],
		)
		self.assertEqual([row["id"] for row in older["rounds"]], ["old-02", "old-01", "old-00"])
		self.assertIsNone(older["cursor"])

	def test_details_ignore_another_source_generation(self):
		self.tasks.append(task(self.process, "other-instance", source_created_at=NOW))
		route = self.diagram()
		self.assertTrue(route.get("can_monitor"))
		details = diagram.get_workflow_state_details("Example Doc", "DOC", route["key"], "Review")
		self.assertEqual(details["tasks"], [])
		self.assertEqual(details["rounds"], [])

	def test_settings_permission_and_missing_process(self):
		diagram.frappe.has_permission.return_value = True
		self.monitorable.return_value = ["Another Workflow"]
		route = self.diagram()
		self.assertEqual(route["settings"], {"name": self.definition.name})
		self.assertFalse(route.get("can_monitor"))
		self.process.status = "Completed"
		self.assertEqual(diagram.get_workflow_diagram("Example Doc", "DOC")["routes"], [])

	def test_details_reject_unknown_route_and_denied_source(self):
		self.assertEqual(diagram.get_workflow_state_details("Example Doc", "DOC", "old", "Review"), {"stale": True})
		self.document.check_permission.side_effect = frappe.PermissionError
		with self.assertRaises(frappe.PermissionError):
			diagram.get_workflow_state_details("Example Doc", "DOC", "old", "Review")

	def test_details_recheck_monitoring_permission_before_every_round_read(self):
		route_key = self.diagram()["key"]
		self.monitorable.return_value = ["Another Workflow"]
		for cursor in (None, '["2026-11-28T12:00:00", "round", "process"]'):
			with self.subTest(cursor=cursor), patch.object(diagram, "_rounds", return_value=[]) as rounds:
				with self.assertRaises(frappe.PermissionError):
					diagram.get_workflow_state_details("Example Doc", "DOC", route_key, "Review", cursor)
				rounds.assert_not_called()

	def test_visibility_of_aggregate_starts_at_readable_references(self):
		diagram._form_references.return_value = ("Review Item", ["HIDDEN", "OPEN"])
		readable = source("OPEN", "Review Item")
		def check_references(*args):
			self.assertTrue(frappe.flags.mute_messages)
			frappe.flags.error_message = "HIDDEN"
			return {"OPEN": readable}

		with patch.object(diagram, "_readable_sources", side_effect=check_references) as load:
			scope = diagram._source_scope(self.document)
		load.assert_called_once_with("Review Item", ["HIDDEN", "OPEN"])
		self.assertEqual(scope, [readable])
		self.assertIsNone(frappe.flags.error_message)


class TestWorkflowDiagramTransition(TestCase):
	def test_finish_transition_records_new_target_atomically(self):
		document = source()
		document.workflow_state = "Correction"
		context = process(document, entered='["Review", "Correction"]')
		with (
			patch.object(service, "is_ready", return_value=True),
			patch.object(service, "active_process", return_value=context),
			patch.object(service, "is_terminal", return_value=False),
			patch.object(service.frappe, "get_doc", return_value=frappe._dict(workflow_state_field="workflow_state")),
			patch.object(service.frappe, "db", Mock()) as database,
		):
			self.assertFalse(service.finish_transition(document, context.workflow, context.name))
			self.assertEqual(database.set_value.call_args.args[2]["current_state"], "Correction")
			self.assertEqual(
				frappe.parse_json(database.set_value.call_args.args[2]["entered_states"]), ["Review", "Correction"],
			)
