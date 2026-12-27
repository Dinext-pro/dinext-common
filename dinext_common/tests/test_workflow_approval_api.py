import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


class TestWorkflowApprovalAPI(unittest.TestCase):
	def api(self):
		try:
			from dinext_common.workflow_approval import api
		except (ImportError, ModuleNotFoundError) as exc:
			self.fail(f"workflow approval API module is missing: {exc}")
		return api

	def test_mutating_api_requires_post(self):
		api = self.api()
		request = SimpleNamespace(method="GET")
		with (
			patch.object(api.frappe.local, "request", request, create=True),
			self.assertRaises(api.frappe.PermissionError),
		):
			api._require_post()

		request.method = "POST"
		with patch.object(api.frappe.local, "request", request, create=True):
			api._require_post()

	def test_vote_delegates_to_engine_with_typed_arguments(self):
		api = self.api()
		expected = {"task": "WT-1", "status": "Completed"}
		with (
			patch.object(api, "_require_post"),
			patch.object(api.engine, "cast_vote", return_value=expected) as cast_vote,
		):
			self.assertEqual(
				api.vote(
					"WT-1",
					transition_uuid="tr-1",
					comment="ok",
					request_id="req-1",
				),
				expected,
			)
		cast_vote.assert_called_once_with(
			"WT-1",
			transition_uuid="tr-1",
			action=None,
			comment="ok",
			request_id="req-1",
			completion_source="Manual",
		)

	def test_queue_loads_transitions_in_order_only_for_readable_tasks(self):
		from dinext_common.workflow_approval import permissions

		api = self.api()
		frappe = api.frappe
		user = "alice@example.com"
		tasks = [
			frappe._dict(name=name, approver=user, reference_doctype="Issue", reference_name=name)
			for name in ("READABLE", "HIDDEN")
		]
		transitions = [
			frappe._dict(
				parent="READABLE",
				transition_uuid=uuid,
				transition_semantic_hash=f"{uuid}-hash",
				action="Approve",
				next_state="Approved",
				allowed_role="Approver",
				comment_is_required=required,
			)
			for uuid, required in (("first", 1), ("second", 0))
		]
		with (
			patch.object(frappe, "session", frappe._dict(user=user)),
			patch.object(frappe, "get_roles", return_value=[]),
			patch.object(permissions, "_batch_read_helper", return_value=None),
			patch.object(frappe, "get_all", side_effect=[tasks, transitions]) as get_all,
			patch.object(frappe, "get_doc") as get_doc,
			patch.object(
				permissions,
				"_has_source_read_permission",
				side_effect=lambda row, _: row["reference_name"] == "READABLE",
			),
		):
			result = api.get_my_queue()

		self.assertEqual([row.name for row in result], ["READABLE"])
		self.assertEqual(
			result[0].available_transitions,
			[
				{
					"transition_uuid": uuid,
					"transition_semantic_hash": f"{uuid}-hash",
					"action": "Approve",
					"next_state": "Approved",
					"allowed": "Approver",
					"comment_is_required": required,
				}
				for uuid, required in (("first", True), ("second", False))
			],
		)
		self.assertEqual(get_all.call_count, 2)
		self.assertEqual(get_all.call_args.args, ("Available Workflow Transitions",))
		self.assertEqual(get_all.call_args.kwargs["filters"]["parent"], ("in", ["READABLE"]))
		self.assertEqual(get_all.call_args.kwargs["order_by"], "idx asc")
		get_doc.assert_not_called()


	def test_personal_queue_binds_each_row_action_to_its_process_and_task(self):
		api = self.api()
		task = api.frappe._dict(name="WT-1", reference_name="Source",
			workflow="Review", workflow_process="PR-1", status="Working", round_status="Open")
		transition = {"action": "Approve", "transition_uuid": "TR-1", "next_state": "Done"}
		with (
			patch.object(api, "_select_task_rows", return_value=[task]),
			patch.object(api, "_available_task_transitions", return_value={task.name: [transition]}),
			patch.object(api.engine, "batch_eligible_task_transition_uuids", return_value={task.name: None}),
			patch.object(api.engine, "domain_handler", return_value=None),
		):
			rows = api._filtered_tasks({}, include_transitions=True)
		self.assertEqual(rows[0]["available_transitions"][0]["targets"], [{
			"name": "Source", "workflow": "Review", "process_id": "PR-1",
			"task_name": "WT-1", "transition_uuid": "TR-1", "next_state": "Done",
		}])

	def test_personal_queue_preserves_only_still_available_ballot_options(self):
		api = self.api()
		task = api.frappe._dict(name="WT-1", reference_doctype="Test Source", workflow="Review",
			status="Working", round_status="Open")
		options = {task.name: [{"transition_uuid": uuid} for uuid in ("approved", "return", "manage")]}
		with (
			patch.object(api.engine, "batch_eligible_task_transition_uuids", return_value={task.name: {"return", "manage"}}),
			patch.object(api.engine, "domain_handler",
				return_value=lambda _workflow, transition: transition["custom_transition_uuid"] == "manage"),
		):
			self.assertEqual(api._filter_live_task_options([task], options), {"WT-1": [{"transition_uuid": "return"}]})


	def test_bulk_returns_itemized_success_and_failure(self):
		api = self.api()
		with (
			patch.object(api, "_require_post"),
			patch.object(
				api,
				"_vote_source_action",
				side_effect=[{"task": "WT-1"}, api.engine.WorkflowApprovalConflictError("closed")],
			),
			patch.object(api.frappe.db, "savepoint"),
			patch.object(api.frappe.db, "release_savepoint"),
			patch.object(api.frappe.db, "rollback"),
		):
			result = api.bulk_vote(
				"Example",
				["EX-1", "EX-2"],
				"Approve",
			)

		self.assertEqual(result["succeeded"][0]["name"], "EX-1")
		self.assertEqual(result["failed"][0]["name"], "EX-2")
		self.assertEqual(result["failed"][0]["error"], "closed")

	def test_report_bulk_deduplicates_task_and_commits_each_success(self):
		api = self.api()
		items = [
			{"task_name": "WT-1", "transition_uuid": "tr-1", "action": "Approve"},
			{"task_name": "WT-1", "transition_uuid": "tr-1", "action": "Approve"},
		]
		with (
			patch.object(api, "_require_post"),
			patch.object(
				api.engine,
				"cast_vote",
				return_value={"task": "WT-1", "status": "Completed"},
			) as cast_vote,
			patch.object(api.frappe.db, "commit") as commit,
		):
			result = api.bulk_task_vote(items)

		self.assertEqual(len(result["succeeded"]), 1)
		cast_vote.assert_called_once()
		commit.assert_called_once()

	def test_legacy_card_state_matches_english_and_russian_position_tasks(self):
		api = self.api()
		seen = {}

		def capture(doctype, filters=None, **kwargs):
			seen["filters"] = filters
			seen["limit"] = kwargs.get("limit_page_length")
			return []

		with (
			patch.object(api.frappe, "get_all", side_effect=capture),
			patch.object(api.frappe, "session", SimpleNamespace(user="approver@example.com")),
		):
			api.get_legacy_number_card_result(
				{
					"doc": "User Timesheet Position",
					"state": "Согласовано",
					"route": "user-timesheet-position",
				}
			)

		self.assertEqual(seen["filters"]["status"], "Completed")
		self.assertEqual(seen["filters"]["next_state"][0], "in")
		self.assertIn("Approved", seen["filters"]["next_state"][1])
		self.assertIn("Согласовано", seen["filters"]["next_state"][1])

	def test_legacy_card_uses_the_owner_display_state_field(self):
		api = self.api()
		filters = {"doc": "Example Request", "state": "Approved", "route": "example-request"}
		site = SimpleNamespace(
			local=SimpleNamespace(site="test"),
			get_hooks=lambda name, default: {"Example Request": ["status"]}
			if name == "workflow_approval_number_card_state_fields" else default,
		)
		with (
			patch.object(api, "frappe", site),
			patch.object(api, "calculate_approval_number_card") as calculate,
		):
			api.get_legacy_number_card_result.__wrapped__(filters)
		calculate.assert_called_once_with(filters, source_state_field="status")

	def test_describe_rebuild_rounds_returns_every_stalled_document(self):
		api = self.api()
		rows = [
			SimpleNamespace(
				approval_round_id="ROUND-2",
				round_status="Conflicted",
				reference_name="DOC-2",
				source_title="Second",
				failure_metadata={
					"reason": "configuration_changed",
					"stable": [],
					"void": [{"action": "Drop"}],
					"added": [],
				},
			),
			SimpleNamespace(
				approval_round_id="ROUND-2",
				round_status="Conflicted",
				reference_name="DOC-2",
				source_title="Second",
				failure_metadata=None,
			),
			SimpleNamespace(
				approval_round_id="ROUND-1",
				round_status="Stalled",
				reference_name="DOC-1",
				source_title="",
				failure_metadata=None,
			),
		]
		# A large cohort on one document must not hide another document's round.
		rows = rows[:2] * 60 + rows[2:]

		def query_rows(*args, limit=0, **kwargs):
			return rows[:limit] if limit else rows

		with (
			patch.object(api.frappe, "get_all", side_effect=query_rows) as get_all,
			patch.object(api, "_caller_is_system_manager", return_value=False),
		):
			result = api.describe_rebuild_rounds("ToDo", ["DOC-1", "DOC-2"])

		self.assertEqual([row["round_id"] for row in result], ["ROUND-2", "ROUND-1"])
		self.assertEqual(result[0]["reference_name"], "DOC-2")
		self.assertEqual(result[0]["configuration_change"]["void"][0]["action"], "Drop")
		self.assertIsNone(result[1]["configuration_change"])
		self.assertEqual(result[1]["source_title"], "DOC-1")
		self.assertFalse(any(row["can_reset"] for row in result))
		self.assertEqual(get_all.call_args.kwargs["filters"]["reference_doctype"], "ToDo")
		self.assertNotIn("User Timesheet", str(get_all.call_args))


	def test_queue_limit_applies_after_authorization(self):
		api = self.api()
		frappe = api.frappe
		rows = [frappe._dict(name=f"WT-{index}") for index in range(501)]

		def fetch(doctype, **options):
			if doctype == "Available Workflow Transitions":
				return []
			start = options["limit_start"]
			return rows[start : start + options["limit_page_length"]]

		with (
			patch.object(frappe, "get_all", side_effect=fetch),
			patch.object(
				api, "get_task_read_checker", return_value=lambda row: row.name == "WT-500"
			),
		):
			self.assertEqual([row.name for row in api.get_my_queue(limit=1)], ["WT-500"])

	def test_registered_management_form_action_uses_the_exact_request_target(self):
		api = self.api()
		source = {"doctype": "User Timesheet Position", "name": "UTP-1", "modified": "2026-11-01"}
		options = {"transition_uuid": "managed", "workflow": "Workflow A", "process_id": "process-a",
			"comment": "return", "request_id": "request", "expected_transition_hash": "current"}
		with (
			patch("dinext_common.workflow_approval.lifecycle.is_engine_enabled", return_value=True),
			patch.object(api, "_require_post"),
			patch.object(api.engine, "domain_handler") as hook,
			patch.object(api, "_vote_source_action") as vote,
		):
			handler = Mock(return_value={"transitioned": True})
			hook.side_effect = lambda _doctype, operation: {"apply_management_transition": handler}.get(operation)
			self.assertEqual(api.apply_workflow(source, "Amend", **options), {"transitioned": True})
			self.assertEqual(hook.call_args_list, [
				call("User Timesheet Position", "before_apply"),
				call("User Timesheet Position", "apply_management_transition"),
			])
			handler.assert_called_once_with("UTP-1", "Amend", expected_modified="2026-11-01", **options)
			vote.assert_not_called()

	def test_domain_guard_blocks_native_and_parallel_actions_before_submission(self):
		api = self.api()
		source = {"doctype": "Example", "name": "EX-1"}
		for enabled in (True, False):
			guard = Mock(side_effect=api.frappe.PermissionError)
			with (
				self.subTest(enabled=enabled),
				patch("dinext_common.workflow_approval.lifecycle.is_engine_enabled", return_value=enabled),
				patch.object(api.engine, "domain_handler", return_value=guard) as hook,
				patch.object(api, "_vote_source_action") as vote,
				patch("frappe.model.workflow.apply_workflow") as native,
			):
				with self.assertRaises(api.frappe.PermissionError):
					api.apply_workflow(source, "Approve")
				hook.assert_called_once_with("Example", "before_apply")
				guard.assert_called_once_with("EX-1", "Approve")
				vote.assert_not_called()
				native.assert_not_called()

	def test_management_form_options_are_visible_without_a_personal_process(self):
		api = self.api()
		from dinext_common.workflow_approval.scenarios import service

		row = api.frappe._dict(doctype="User Timesheet Position", name="UTP-1")
		with (
			patch("dinext_common.workflow_approval.lifecycle.is_engine_enabled", return_value=True),
			patch.object(api.frappe, "session", api.frappe._dict(user="author@example.invalid")),
			patch.object(api.frappe, "get_doc", return_value=row),
			patch.object(api.frappe, "get_all", return_value=[]) as tasks,
			patch.object(service, "is_ready", return_value=True),
			patch.object(service, "get_context", return_value={"workflow": "Customer", "process_id": None}),
			patch.object(api.engine, "domain_handler") as hook,
		):
			row.check_permission = unittest.mock.Mock()
			hook.return_value.return_value = [{"action": "Publish", "custom_transition_uuid": "managed"}]
			self.assertEqual(api.get_transitions(row), [{"action": "Publish", "custom_transition_uuid": "managed"}])
			row.check_permission.assert_called_once_with("read")
			tasks.assert_not_called()
