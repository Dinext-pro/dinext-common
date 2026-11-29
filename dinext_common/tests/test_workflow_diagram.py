"""Read the process diagram by source permission and process identity."""

from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from frappe.tests.utils import FrappeTestCase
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


def transition(start, end, role, policy=None, minimum=None, **fields):
	return frappe._dict(
		state=start, next_state=end, allowed=role,
		custom_parallel_approval_policy=policy, custom_minimum_approvals=minimum, **fields,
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
				self.assertIn({"from": "Editing", "to": "Review", "indirect": False, "rules": []}, route["edges"])

	def test_converging_approval_follows_the_intermediate_branch(self):
		self.definition.states.append(frappe._dict(state="Escalated", is_optional_state=1))
		self.definition.transitions[2:2] = [
			frappe._dict(state="Review", next_state="Escalated"),
			frappe._dict(state="Escalated", next_state="Approved"),
			frappe._dict(state="Escalated", next_state="Review"),
			frappe._dict(state="Escalated", next_state="Escalated"),
		]
		self.process.entered_states = '["Escalated"]'

		route = self.diagram()
		columns = {node["state"]: node["column"] for node in route["nodes"]}
		self.assertGreater(columns["Approved"], columns["Escalated"])
		self.assertGreater(columns["Escalated"], columns["Review"])
		self.assertEqual(columns["Escalated"], columns["Rejected"])
		self.assertEqual([state for state in columns if columns[state] == columns["Escalated"]],
			["Escalated", "Rejected"])
		self.assertIn({"from": "Escalated", "to": "Review", "indirect": False, "rules": []}, route["edges"])
		self.assertIn({"from": "Escalated", "to": "Escalated", "indirect": False, "rules": []}, route["edges"])

	def test_diagram_readers_see_distinct_configured_rules_for_direct_transitions(self):
		self.monitorable.return_value = []
		self.definition.transitions = [
			transition("Review", "Approved", "Finance", "All", 9, condition="Private condition"),
			transition("Correction", "Approved", "Hidden exit", "All"),
			transition("Review", "Approved", "Managers", "  ", 9, custom_all_users_with_role=1),
			transition("Review", "Correction", "Hidden entry"),
			transition("Review", "Approved", "Directors", "Minimum", "12", eligible_approvers=["private@example.com"]),
			transition("Review", "Approved", "Finance", " All ", action="Another decision"),
			transition("Review", "Approved", "Directors", "Minimum", 3),
			transition("Review", "Approved", "Invalid policy", "Unsupported"),
			transition("Review", "Approved", "Invalid minimum", "Minimum", 0),
			transition("Review", "Approved", "Fractional minimum", "Minimum", 2.5),
			transition("Review", "Approved", "   ", "All"),
			transition("Review", "Rejected", "Invalid rejection rule", "Minimum", -1),
		]

		route = self.diagram()
		self.assertFalse(route["can_monitor"])
		self.assertEqual(route["edges"], [
			{"from": "Review", "to": "Approved", "indirect": False, "rules": [
				{"policy": "All", "minimum": None, "role": "Finance"},
				{"policy": "Any", "minimum": None, "role": "Managers"},
				{"policy": "Minimum", "minimum": 12, "role": "Directors"},
				{"policy": "Minimum", "minimum": 3, "role": "Directors"},
			]},
			{"from": "Review", "to": "Rejected", "indirect": False, "rules": []},
		])

	def test_indirect_arrows_include_only_rules_that_can_reach_the_displayed_destination(self):
		self.definition.states.extend(
			frappe._dict(state=state, is_optional_state=1)
			for state in ("Loop", "Another branch", "Dead end", "Alternative")
		)
		self.definition.transitions = [
			transition("Correction", "Approved", "Approval exit", "Minimum", 3),
			transition("Review", "Correction", "Entry", "All"),
			transition("Review", "Another branch", "Second branch entry"),
			transition("Correction", "Loop", "Cycle entry"),
			transition("Loop", "Rejected", "Rejection exit", "All"),
			transition("Loop", "Correction", "Cycle return"),
			transition("Another branch", "Rejected", "Second branch exit", "Minimum", 2),
			transition("Review", "Dead end", "Unreachable entry"),
			transition("Dead end", "Dead end", "Unreachable loop"),
			transition("Review", "Alternative", "Entry", "All"),
			transition("Alternative", "Approved", "Approval exit", "Minimum", 3),
			transition("Approved", "Rejected", "After visible approval"),
		]

		route = self.diagram()
		edges = {edge["to"]: edge for edge in route["edges"] if edge["from"] == "Review"}
		self.assertEqual(edges, {
			"Approved": {"from": "Review", "to": "Approved", "indirect": True, "rules": [
				{"policy": "Minimum", "minimum": 3, "role": "Approval exit"},
				{"policy": "All", "minimum": None, "role": "Entry"},
				{"policy": "Any", "minimum": None, "role": "Cycle entry"},
				{"policy": "Any", "minimum": None, "role": "Cycle return"},
			]},
			"Rejected": {"from": "Review", "to": "Rejected", "indirect": True, "rules": [
				{"policy": "All", "minimum": None, "role": "Entry"},
				{"policy": "Any", "minimum": None, "role": "Second branch entry"},
				{"policy": "Any", "minimum": None, "role": "Cycle entry"},
				{"policy": "All", "minimum": None, "role": "Rejection exit"},
				{"policy": "Any", "minimum": None, "role": "Cycle return"},
				{"policy": "Minimum", "minimum": 2, "role": "Second branch exit"},
			]},
		})
		self.assertEqual({node["state"] for node in route["nodes"]}, {"Editing", "Review", "Approved", "Rejected"})

	def test_current_overview_counts_votes_and_assignments(self):
		self.tasks.extend([
			task(self.process, "waiting", status="Working", deadline_due_at="2026-11-28 11:00:00"),
			task(self.process, "vote", status="Completed", deadline_due_at=NOW, completed_at=NOW),
			task(self.process, "late", status="Completed", deadline_due_at="2026-11-28 11:59:00", completed_at=NOW),
			task(self.process, "automatic", status="Completed", completion_source="Automatic Unchanged"),
			task(self.process, "cancelled", status="Cancelled"),
		])
		self.tasks.append(task(self.process, "old", approval_round_id="old", status="Completed",
			round_status="Cancelled", creation="2026-11-24 12:00:00"))
		route = self.diagram()
		node = next(node for node in route["nodes"] if node["state"] == "Review")
		self.assertEqual(node["segments"], dict(on_time=1, late=1, overdue=1, waiting=0, completed=1))

	def test_overview_ignores_rounds_from_another_source_generation(self):
		self.tasks.append(task(self.process, "other-instance", source_created_at=NOW, workflow_state="Correction"))
		self.assertNotIn("Correction", [node["state"] for node in self.diagram()["nodes"]])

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
			with self.subTest(cursor=cursor), patch.object(diagram, "_state_task_query") as query:
				with self.assertRaises(frappe.PermissionError):
					diagram.get_workflow_state_details("Example Doc", "DOC", route_key, "Review", cursor)
				query.assert_not_called()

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


class TestWorkflowDiagramHistory(FrappeTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("workflow_diagram_history")
		self.addCleanup(frappe.db.rollback, save_point="workflow_diagram_history")
		self.prefix = "_Test Diagram " + frappe.generate_hash(length=10)
		self.source = source(self.prefix, "Project")
		self.references = [source(f"{self.prefix}-{suffix}", "Note") for suffix in ("A", "B")]
		self.definition = definition()
		self.definition.name = self.prefix
		self.processes = [self.store_process(reference) for reference in self.references]
		self.monitorable = self.enterContext(patch.object(
			permissions, "get_monitorable_workflows", return_value=[self.definition.name],
		))
		self.enterContext(patch.object(diagram, "_enabled", return_value=True))
		self.enterContext(patch.object(diagram, "_source", return_value=self.source))
		self.enterContext(patch.object(diagram, "_source_scope", return_value=self.references))
		self.enterContext(patch.object(diagram, "now_datetime", return_value=NOW))
		self.aliases = self.enterContext(patch.object(diagram.localization, "_state_names", return_value={}))
		self.route_key = next(iter(diagram._group_routes(self.source, self.references)))

	def store_process(self, reference):
		row = process(reference, name=reference.name, workflow=self.definition.name)
		frappe.get_doc({"doctype": service.PROCESS, **row}).db_insert()
		frappe.get_doc({
			"doctype": service.CONTEXT, "name": row.source_key, "active_process": row.name,
			"reference_doctype": row.reference_doctype, "reference_name": row.reference_name,
			"source_created_at": row.source_created_at,
		}).db_insert()
		return row

	def store_task(self, target, name, **values):
		row = task(target, f"{self.prefix}-{name}", **values)
		frappe.get_doc({"doctype": "Workflow Task", **row}).db_insert()

	def details(self, state="Review", cursor=None):
		with (
			patch.object(frappe, "get_cached_doc", return_value=self.definition),
			patch.object(diagram, "_workflow_graph", side_effect=AssertionError("Details must not build the graph")),
		):
			return diagram.get_workflow_state_details(self.source.doctype, self.source.name, self.route_key, state, cursor)

	@contextmanager
	def task_reads(self):
		reads = []
		original = frappe.db.sql

		def count(*args, **kwargs):
			rows = original(*args, **kwargs)
			if "tabWorkflow Task" in str(args[0]):
				reads.append(len(rows))
			return rows

		with patch.object(frappe.local.db, "sql", side_effect=count):
			yield reads

	def test_page_reads_only_selected_rounds_and_first_page_reads_current_assignments(self):
		first, second = self.processes
		self.aliases.return_value = {"Legacy Approved": "Approved"}
		display_label = "Shared description"
		labels = {(p.reference_doctype, p.reference_name): display_label for p in self.processes}
		self.enterContext(patch.object(diagram, "_reference_labels", return_value=labels))
		frappe.db.set_value(service.PROCESS, second.name, "current_state", "Correction")
		opened_at = get_datetime("2026-11-26 11:00:00.123456")
		for number in range(1, 25):
			round_id = f"round-{number:02}"
			self.store_task(first, round_id, approval_round_id=round_id,
				status="Completed", round_status="Transitioned", creation=opened_at)
		self.store_task(first, "second-vote", approval_round_id="round-24", status="Completed",
			round_status="Transitioned", creation=NOW)
		for target in self.processes:
			self.store_task(target, f"tie-{target.name}", approval_round_id="round-00",
				status="Completed", round_status="Open" if target is second else "Transitioned", creation=opened_at)
		comment = "Approved <with a note>\nReady for delivery"
		self.store_task(first, "current-vote", approval_round_id="current", creation=CREATION,
			status="Completed", completed_at=NOW, action="Approve", next_state="Legacy Approved", vote_comment=comment)
		self.store_task(first, "current-assignment", approval_round_id="current", creation=NOW)
		self.store_task(first, "current-cancelled", approval_round_id="current", status="Cancelled",
			creation="2026-11-29 12:00:00")
		unreadable = self.store_process(source(f"{self.prefix}-hidden", "Note"))
		self.store_task(unreadable, "unreadable", approval_round_id="unreadable")
		self.store_task(first, "other-workflow", approval_round_id="other-workflow", workflow="Another Workflow")
		self.store_task(first, "old-source", approval_round_id="old-source", source_created_at=NOW)
		self.store_task(first, "other-source", approval_round_id="other-source", reference_name=second.reference_name)
		for number in range(30):
			self.store_task(first, f"other-{number}", approval_round_id=f"other-{number}", workflow_state="Correction")

		with self.task_reads() as reads:
			page = self.details()
		self.assertIn("current_rounds", page)
		self.assertCountEqual(reads, [26, 26, 3])
		self.assertEqual(len(page["tasks"]), 1)
		self.assertEqual(page["tasks"][0]["status"], "Working")
		self.assertEqual(page["tasks"][0]["reference"], display_label)
		current, = page["current_rounds"]
		self.assertEqual({key: value for key, value in current.items() if key != "tasks"}, {
			"id": "current", "opened_at": CREATION, "status": "Open", "reference": display_label,
			"reference_key": first.reference_name, "current": True,
		})
		self.assertEqual([row["status"] for row in current["tasks"]], ["Completed", "Working", "Cancelled"])
		vote = current["tasks"][0]
		self.assertEqual((vote["decision"], vote["next_state"], vote["comment"], vote["at"]),
			("Approve", "Approved", comment, NOW))
		self.assertEqual(page["rounds"][0]["opened_at"], opened_at)
		self.assertEqual(len(page["rounds"][0]["votes"]), 2)
		self.assertEqual([round["id"] for round in page["rounds"]], [f"round-{n:02}" for n in range(24, -1, -1)])
		self.assertEqual(page["rounds"][-1]["reference"], display_label)
		self.assertEqual(page["rounds"][-1]["reference_key"], second.reference_name)
		self.assertEqual(page["rounds"][-1]["status"], "Open")
		self.assertTrue(all(row["current"] is False for row in page["rounds"]))

		with self.task_reads() as reads:
			older = self.details(cursor=page["cursor"])
		self.assertCountEqual(reads, [2, 4])
		self.assertEqual(older["tasks"], [])
		self.assertEqual(older["current_rounds"], [])
		self.assertEqual([(row["id"], row["reference_key"], row["current"]) for row in older["rounds"]],
			[("round-00", first.reference_name, False), ("current", first.reference_name, True)])
		self.assertEqual([row["status"] for row in older["rounds"][-1]["votes"]], ["Completed", "Cancelled"])
		self.assertEqual(older["rounds"][-1]["votes"][0], vote)
		self.assertIsNone(older["cursor"])

		with (
			self.task_reads() as reads,
			patch.object(diagram, "_source", side_effect=frappe.PermissionError),
			self.assertRaises(frappe.PermissionError),
		):
			self.details(cursor=page["cursor"])
		self.assertEqual(reads, [])

		self.monitorable.return_value = []
		with self.task_reads() as reads, self.assertRaises(frappe.PermissionError):
			self.details(cursor=page["cursor"])
		self.assertEqual(reads, [])

	def test_direct_document_current_round_has_no_reference_key(self):
		target = self.processes[0]
		document = self.references[0]
		self.store_task(target, "all-voted", status="Completed", round_status="Finalizing")
		self.source = document
		self.route_key = next(iter(diagram._group_routes(document, [document])))
		with (
			patch.object(diagram, "_source", return_value=document),
			patch.object(diagram, "_source_scope", return_value=[document]),
		):
			page = self.details()
		self.assertIn("current_rounds", page)
		current, = page["current_rounds"]
		past, = page["rounds"]
		for round in (current, past):
			self.assertIsNone(round["reference"])
			self.assertIsNone(round["reference_key"])
			self.assertTrue(round["current"])
		self.assertEqual(current["tasks"], past["votes"])
		self.assertEqual(page["tasks"], [])

	def test_retained_legacy_alias_requires_a_task_from_the_same_source_incarnation(self):
		target = self.processes[0]
		self.aliases.return_value = {"Legacy Review": "Historical Review"}
		self.store_task(target, "foreign", approval_round_id="foreign", workflow_state="Legacy Review",
			source_created_at=NOW)
		with self.task_reads() as reads:
			self.assertEqual(self.details("Historical Review"), {"stale": True})
		self.assertEqual(reads, [0])

		self.store_task(target, "retained", approval_round_id="retained", workflow_state="Legacy Review",
			status="Completed", round_status="Transitioned", vote_comment="Retained decision")
		with self.task_reads() as reads:
			details = self.details("Historical Review")
		self.assertCountEqual(reads, [1, 1, 1])
		self.assertEqual(details["tasks"], [])
		self.assertEqual([round["id"] for round in details["rounds"]], ["retained"])
		self.assertEqual(details["rounds"][0]["votes"][0]["comment"], "Retained decision")
		self.assertEqual(self.details("legacy review"), {"stale": True})

	def test_current_assignments_stay_in_newest_round_order(self):
		first, second = self.processes
		self.store_task(first, "older-first-vote", approval_round_id="older", creation=CREATION, status="Completed")
		self.store_task(first, "older-assignment", approval_round_id="older", creation=NOW)
		self.store_task(second, "newer-first-assignment", approval_round_id="newer", creation="2026-11-24 11:00:00")
		self.store_task(second, "newer-second-assignment", approval_round_id="newer", creation="2026-11-29 12:00:00")

		self.assertEqual([row["reference"] for row in self.details()["tasks"]],
			[second.reference_name, second.reference_name, first.reference_name])
