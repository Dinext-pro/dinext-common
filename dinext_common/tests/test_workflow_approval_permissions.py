import unittest
from types import SimpleNamespace
from unittest.mock import patch


class TestWorkflowApprovalPermissions(unittest.TestCase):
	def permissions(self):
		try:
			from dinext_common.workflow_approval import permissions
		except (ImportError, ModuleNotFoundError) as exc:
			self.fail(f"workflow approval permissions module is missing: {exc}")
		return permissions

	def task(self, **overrides):
		values = {
			"name": "WT-001",
			"approver": "alice@example.com",
			"user": "alice@example.com",
			"workflow": "Example Workflow",
			"reference_doctype": "Example",
			"reference_name": "EX-001",
			"source_deleted_at": None,
		}
		values.update(overrides)
		return SimpleNamespace(**values)

	def test_generic_approval_cards_do_not_grant_edit_access_from_workflow_task(self):
		permissions = self.permissions()
		card = {
			"name": "My copied approval card",
			"type": "Custom",
			"method": "dinext_common.workflow_approval.api.open_approval_count",
			"module": "Dinext Common",
			"document_type": "Workflow Task",
			"is_standard": 1,
			"is_public": 1,
		}
		user = "manager@example.com"
		with patch.object(permissions.frappe, "get_roles", return_value=["Dashboard Manager"]):
			self.assertTrue(permissions.has_public_number_card_permission(card, "read", user))
			self.assertIs(permissions.has_public_number_card_permission(card, "write", user), False)
			self.assertIsNone(permissions.has_public_number_card_permission({**card, "is_standard": 0}, "write", user))
		with patch.object(permissions.frappe, "get_roles", return_value=["System Manager"]):
			self.assertIs(permissions.has_public_number_card_permission(card, "write", user), True)

	def test_monitoring_card_list_scope_matches_individual_card_read(self):
		permissions = self.permissions()
		user = "approver@example.com"
		method = "dinext_common.workflow_approval.api.open_control_round_count"
		card = {"name": "Copied monitoring card", "type": "Custom", "method": method}
		with (
			patch.object(permissions.frappe, "get_roles", return_value=["Desk User"]),
			patch.object(permissions, "get_monitorable_workflows", return_value=[]) as monitored,
			patch.object(permissions, "require_no_workflow_shares"),
		):
			condition = permissions.get_approval_number_card_query_conditions(user)
			self.assertIn("NOT IN", condition)
			self.assertTrue(condition.startswith("(") and condition.endswith(")"))
			self.assertIn(method, condition)
			self.assertNotIn("Открытые раунды", condition)
			self.assertFalse(permissions.has_public_number_card_permission(card, "read", user))
			monitored.return_value = ["Example Workflow"]
			self.assertIsNone(permissions.get_approval_number_card_query_conditions(user))
			self.assertTrue(permissions.has_public_number_card_permission(card, "read", user))

	def test_workflow_documents_use_standard_permission_hooks(self):
		from dinext_common import hooks

		for doctype in ("Workflow Task", "Workflow Action"):
			self.assertIn(doctype, hooks.has_permission)
			self.assertIn(doctype, hooks.permission_query_conditions)
		self.assertNotIn("Workflow Task", getattr(hooks, "final_permission_query_conditions", {}))

	def test_task_list_names_are_qualified_for_permission_joins(self):
		permissions = self.permissions()
		with (
			patch.object(permissions, "require_no_workflow_shares"),
			patch.object(permissions, "_readable_task_names", return_value=["WT-READABLE"]),
		):
			condition = permissions.get_workflow_task_permission_query_conditions("manager@example.com")
		self.assertIn('`tabWorkflow Task`.`name`', condition)
		self.assertIn("WT-READABLE", condition)

	def test_loading_app_hooks_preserves_core_workflow_action_filter(self):
		from importlib import reload

		from frappe.workflow.doctype.workflow_action import workflow_action

		from dinext_common import hooks

		core_filter = workflow_action.get_permission_query_conditions
		reload(hooks)
		self.assertIs(workflow_action.get_permission_query_conditions, core_filter)
		self.assertFalse(getattr(core_filter, "_dinext_relaxed", False))

	def test_core_workflow_action_filter_keeps_open_role_or_user_rules(self):
		from frappe.workflow.doctype.workflow_action import workflow_action

		with (
			patch.object(workflow_action.frappe, "get_roles", return_value=["Desk User"]),
			patch.object(workflow_action.frappe.db, "escape", return_value="'alice@example.com'"),
		):
			condition = workflow_action.get_permission_query_conditions("alice@example.com")

		self.assertIn("Workflow Action Permitted Role", condition)
		self.assertIn("Desk User", condition)
		self.assertIn("`tabWorkflow Action`.`user`='alice@example.com'", condition)
		self.assertIn("`tabWorkflow Action`.`status`='Open'", condition)
		self.assertEqual(workflow_action.get_permission_query_conditions("Administrator"), "")

	def test_action_adds_task_boundary_only_for_linked_actions(self):
		permissions = self.permissions()
		user = "alice@example.com"
		fields = {"name": "WA-001", "reference_doctype": "Example", "reference_name": "EX-001"}
		linked = {**fields, "custom_workflow_task": "WT-001"}
		with (
			patch.object(permissions, "require_no_workflow_shares") as require_no_shares,
			patch.object(permissions.frappe, "get_doc", return_value=self.task()) as get_task,
			patch.object(permissions, "has_workflow_task_permission", return_value=False) as can_read,
		):
			self.assertIsNone(permissions.has_workflow_action_permission(fields, "read", user))
			get_task.assert_not_called()
			require_no_shares.assert_not_called()
			self.assertFalse(permissions.has_workflow_action_permission(linked, "read", user))
			require_no_shares.assert_called_once_with("Workflow Action", user, "WA-001")
			can_read.return_value = True
			self.assertIsNone(permissions.has_workflow_action_permission(linked, "read", user))
			self.assertFalse(permissions.has_workflow_action_permission(
				{**linked, "reference_name": "DIFFERENT"}, "read", user
			))

	def test_platform_enforces_linked_action_access_with_its_supported_hook(self):
		import frappe
		from frappe import permissions as platform

		from dinext_common import hooks

		has_final_hook = callable(getattr(platform, "has_final_permission", None))
		hook_name = "final_has_permission" if has_final_hook else "has_permission"
		action_hook = getattr(hooks, hook_name)["Workflow Action"]
		permissions = self.permissions()
		linked = frappe._dict(
			doctype="Workflow Action", name="WA-001", reference_doctype="Example",
			reference_name="EX-001", custom_workflow_task="WT-001",
		)
		unlinked = frappe._dict(linked, custom_workflow_task=None)

		def get_hooks(name, *args, **kwargs):
			return {"Workflow Action": [action_hook]} if name == hook_name else {}

		with (
			patch.object(frappe, "get_hooks", side_effect=get_hooks),
			patch.object(frappe, "get_installed_apps", return_value=["dinext_common"]),
			patch.object(frappe, "get_doc", return_value=self.task()),
			patch.object(permissions, "require_no_workflow_shares"),
			patch.object(permissions, "has_workflow_task_permission", return_value=False) as can_read,
		):
			if has_final_hook:
				self.assertFalse(platform.has_permission(
					"Workflow Action", doc=linked, user="Administrator", raise_exception=False,
				))
				self.assertTrue(platform.has_permission("Workflow Action", doc=unlinked, user="Administrator"))
				can_read.assert_called_once()
			else:
				reader = "alice@example.com"
				self.assertFalse(platform.has_controller_permissions(linked, "read", user=reader))
				can_read.assert_called_once()
				can_read.return_value = True
				self.assertTrue(platform.has_controller_permissions(linked, "read", user=reader))
				self.assertTrue(platform.has_controller_permissions(unlinked, "read", user=reader))
				self.assertEqual(can_read.call_count, 2)

	def test_action_ordinary_hook_falls_back_when_final_permission_is_unavailable(self):
		from frappe import permissions as platform

		from dinext_common import hooks

		permissions = self.permissions()
		action = {"name": "WA-001", "custom_workflow_task": "WT-001"}
		user = "alice@example.com"
		normal_hook = getattr(permissions, hooks.has_permission["Workflow Action"].rsplit(".", 1)[-1])
		with patch.object(permissions, "has_workflow_action_permission", return_value=False) as gate:
			with patch.object(platform, "has_final_permission", None, create=True):
				self.assertIs(normal_hook(action, "read", user), False)
			gate.assert_called_once_with(action, "read", user, False)
			gate.reset_mock()
			with patch.object(platform, "has_final_permission", create=True):
				self.assertIsNone(normal_hook(action, "read", user))
			gate.assert_not_called()

	def test_action_cannot_be_shared_to_extend_the_source_boundary(self):
		import frappe

		permissions = self.permissions()
		share = frappe._dict(share_doctype="Workflow Action", share_name="WA-001", read=1)
		with (
			patch.object(permissions, "_workflow_action_supports_task_link", return_value=True),
			patch.object(frappe.db, "get_value", return_value="WT-001") as get_link,
			patch.object(frappe, "throw", side_effect=frappe.PermissionError),
		):
			with self.assertRaises(frappe.PermissionError):
				permissions.validate_workflow_docshare(share)
			get_link.return_value = None
			permissions.validate_workflow_docshare(share)

	def test_action_list_checks_existing_shares_and_limits_linked_source(self):
		permissions = self.permissions()
		user = "alice@example.com"
		with (
			patch.object(permissions, "_workflow_action_supports_task_link", return_value=True),
			patch.object(permissions, "_has_workflow_share", return_value=True) as has_share,
			patch.object(permissions, "_readable_task_names", return_value=["WT-READABLE"]),
		):
			with self.assertRaises(permissions.WorkflowReadBlocked):
				permissions.get_workflow_action_permission_query_conditions(user)
			has_share.return_value = False
			condition = permissions.get_workflow_action_permission_query_conditions(user)
		self.assertIn("IS NULL", condition)
		self.assertIn("WT-READABLE", condition)
		self.assertIn("reference_name", condition)

	def test_vote_uses_the_effective_session_without_rechecking_delegation(self):
		import frappe

		from dinext_common.workflow_approval import acting, engine
		from dinext_common.workflow_approval.scenarios import service

		class ReachedSourceValidation(Exception):
			pass

		user = "approver@example.com"
		task = frappe._dict(name="WT-001", approver=user, status="Working", round_status="Open")
		for performer in ("Administrator", "deputy@example.com"):
			session = frappe._dict(user=user, data=frappe._dict(impersonated_by=performer))
			with (
				self.subTest(performer=performer),
				patch.object(frappe, "session", session),
				patch.object(frappe, "get_installed_apps", return_value=["dinext_deputies"]),
				patch.object(frappe.db, "get_value", return_value=1),
				patch.object(frappe.db, "exists", return_value=None) as lookup,
				patch.object(service, "validate_task", side_effect=ReachedSourceValidation),
			):
				self.assertEqual(acting.current(), (performer, user))
				with self.assertRaises(ReachedSourceValidation):
					engine._cast_locked_vote(task, {}, "approve", None, "", None, "Manual", False)
				lookup.assert_not_called()

	def test_impersonation_cannot_vote_on_another_effective_users_task(self):
		import frappe

		from dinext_common.workflow_approval import engine

		session = frappe._dict(user="reader@example.com", data=frappe._dict(impersonated_by="Administrator"))
		task = frappe._dict(approver="approver@example.com", status="Working", round_status="Open")
		with patch.object(frappe, "session", session), self.assertRaisesRegex(
			frappe.PermissionError, "Only the snapshotted approver",
		):
			engine._cast_locked_vote(task, {}, "approve", None, "", None, "Manual", False)

	def test_queued_submission_rechecks_source_before_granting_finalization_authority(self):
		import frappe
		from frappe.core.doctype.submission_queue.submission_queue import SubmissionQueue
		from frappe.model import workflow

		from dinext_common.workflow_approval import engine, queued_submission
		from dinext_common.workflow_approval.scenarios import compat

		user = "approver@example.com"
		source = frappe._dict(doctype="Issue", name="ISS-1", status="Open", docstatus=0)
		submitted = frappe._dict(source, status="Closed")
		task = SimpleNamespace(workflow="Issue Approval", workflow_state="Open")
		record = SimpleNamespace(job_id="test-workflow-job")
		pending = {"actor": user, "winner": {
			"state": "Open", "next_state": "Closed", "transition_uuid": "close",
			"transition_semantic_hash": "hash",
		}}
		queue = object.__new__(queued_submission.DinextSubmissionQueue)
		queue.name = "QUEUE-1"
		seen = []

		def source_permission(doc, actor):
			seen.append((doc.name, actor, frappe.session.user, compat.is_authorized_finalization(doc)))
			return False

		with (
			patch.object(queued_submission, "pending", return_value=pending),
			patch.object(queue, "_lock_attempt", return_value=(source, task, pending, record)),
			patch.object(SubmissionQueue, "update_job_id"),
			patch.object(frappe, "get_doc", return_value=SimpleNamespace(workflow_state_field="status")),
			patch.object(frappe, "get_installed_apps", return_value=["dinext_deputies"]),
			patch.object(frappe.db, "get_value", side_effect=lambda doctype, *args, **kwargs: 1 if doctype == "User" else None),
			patch.object(frappe.db, "exists", return_value=None) as delegation_lookup,
			patch.object(engine, "_round_matches_source", return_value=True),
			patch.object(engine, "_state_docstatus", return_value=1),
			patch.object(engine, "_has_source_read_permission", side_effect=source_permission),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(workflow, "get_transitions", return_value=[]) as transitions,
			patch("frappe.core.doctype.submission_queue.submission_queue.get_current_job", return_value=SimpleNamespace(id=record.job_id)),
		):
			queue._run_pending(task, submitted, "Submit")
			self.assertEqual(seen, [("ISS-1", user, user, False)])
			seen.clear()
			pending["votes"] = [{"performer": {"performed_by": "Administrator", "performed_as": user}}]
			queue._run_pending(task, submitted, "Submit")
			self.assertEqual(seen, [("ISS-1", user, user, False)])
			delegation_lookup.assert_not_called()
			transitions.assert_not_called()

	def test_queued_worker_rechecks_pending_candidates_and_counts_accepted_votes(self):
		import frappe
		from frappe.core.doctype.submission_queue.submission_queue import SubmissionQueue
		from frappe.model import workflow as native

		from dinext_common.workflow_approval import engine, queued_submission

		source = frappe._dict(doctype="Issue", name="ISS-1", status="Open", docstatus=0)
		workflow = SimpleNamespace(workflow_state_field="status")
		approver, other = "approver@example.com", "other@example.com"
		winner = {"transition_uuid": "approve", "next_state": "Closed", "threshold": 2}
		task = frappe._dict(
			name="WT-001", workflow="Issue Approval", workflow_state="Open", approval_round_id="ROUND",
			approver=approver, status="Working", round_manifest={"transitions": [winner]},
			available_workflow_transitions=[SimpleNamespace(transition_uuid="approve")],
		)
		other_task = frappe._dict(
			task, name="WT-002", approver=other,
			available_workflow_transitions=[SimpleNamespace(transition_uuid="return")],
		)
		staged = [
			{"task_name": task.name, "transition_uuid": "approve"},
			{"task_name": other_task.name, "transition_uuid": "return"},
		]
		data = {"winner": winner, "votes": staged}
		queue = object.__new__(queued_submission.DinextSubmissionQueue)
		queue.pending_task = task
		queue.submission_document = frappe._dict(source, status="Closed")
		queue.submission_action = "Submit"
		eligible = {"approve": {approver}, "return": set()}
		accepted = [frappe._dict(
			name="WT-ACCEPTED", status="Completed", transition_uuid="approve", approver="past@example.com",
		)]
		with (
			patch.object(frappe, "session", frappe._dict(user=approver)),
			patch.object(queued_submission, "_", side_effect=lambda message: message),
			patch.object(SubmissionQueue, "update_job_id"),
			patch.object(queue, "_lock_attempt", return_value=(source, task, data, SimpleNamespace(job_id="job"))),
			patch.object(frappe, "get_doc", side_effect=lambda doctype, *args, **kwargs: workflow if doctype == "Workflow" else other_task),
			patch.object(frappe.db, "get_value", return_value=1),
			patch.object(frappe.db, "get_values", return_value=accepted) as count_votes,
			patch.object(engine, "_round_matches_source", return_value=True),
			patch.object(engine, "_state_docstatus", return_value=1),
			patch.object(engine, "_has_source_read_permission", return_value=True),
			patch.object(engine, "_live_eligibility", return_value=eligible) as live_policy,
			patch.object(engine, "get_content_fingerprint", return_value="fingerprint"),
			patch.object(native, "get_transitions", return_value=[winner]),
			patch.object(native, "has_approval_access", return_value=True),
		):
			with self.assertRaises(frappe.PermissionError):
				queue.update_job_id("job")
			count_votes.assert_not_called()
			eligible["return"].add(other)
			queue.update_job_id("job")
			self.assertEqual(queue.vote_fingerprint, "fingerprint")
			self.assertTrue(count_votes.call_args.kwargs["for_update"])
			accepted.clear()
			with self.assertRaises(engine.WorkflowApprovalConflictError):
				queue.update_job_id("job")
			count_votes.reset_mock()
			live_policy.return_value = None
			queue.update_job_id("job")
			count_votes.assert_not_called()

	def test_engine_checks_source_controller_as_candidate_without_inheriting_caller_cache(self):
		import frappe

		from dinext_common.workflow_approval import engine

		actor = "approver@example.com"
		seen = []
		session = frappe._dict(user="requester@example.com", sid="unchanged")
		local = SimpleNamespace(user_perms={"Project": ["OPERATOR"]}, role_permissions={"operator": 1})

		class RestrictedSource:
			def has_permission(self, permtype):
				seen.append((permtype, session.user, local.user_perms, local.role_permissions))
				return False

		with (
			patch.object(frappe, "session", session),
			patch.object(frappe, "local", local),
			patch.object(frappe, "flags", frappe._dict()),
			patch.object(frappe, "get_meta", return_value=SimpleNamespace(is_virtual=False)),
			patch("frappe.model.base_document.get_controller", return_value=RestrictedSource),
			patch.object(frappe, "get_doc", return_value=RestrictedSource()),
			patch.object(frappe, "has_permission", return_value=True),
		):
			self.assertFalse(engine._has_source_read_permission({"doctype": "Example", "name": "EX-001"}, actor))
		self.assertEqual(seen, [("read", actor, None, {})])
		self.assertEqual(session.user, "requester@example.com")
		self.assertEqual(session.sid, "unchanged")
		self.assertEqual(local.user_perms, {"Project": ["OPERATOR"]})
		self.assertEqual(local.role_permissions, {"operator": 1})

	def test_approver_can_read_task_only_with_source_permission(self):
		permissions = self.permissions()
		task = self.task()

		with patch.object(permissions, "_has_source_read_permission", return_value=True):
			self.assertTrue(
				permissions.has_workflow_task_permission(task, "read", "alice@example.com")
			)
		with patch.object(permissions, "_has_source_read_permission", return_value=False):
			self.assertFalse(
				permissions.has_workflow_task_permission(task, "read", "alice@example.com")
			)

	def test_direct_task_mutations_are_denied(self):
		permissions = self.permissions()

		for permission_type in ("create", "write", "delete", "share", "submit", "cancel"):
			self.assertFalse(
				permissions.has_workflow_task_permission(
					self.task(),
					permission_type,
					"Administrator",
				)
			)

	def test_deleted_source_history_is_visible_only_to_approver_or_system_manager(self):
		permissions = self.permissions()
		task = self.task(source_deleted_at="2026-01-02")

		self.assertTrue(permissions.has_workflow_task_permission(task, "read", "alice@example.com"))
		with patch.object(permissions.frappe, "get_roles", return_value=["Approval Monitor"]):
			self.assertFalse(
				permissions.has_workflow_task_permission(task, "read", "monitor@example.com")
			)
		with patch.object(permissions.frappe, "get_roles", return_value=["System Manager"]):
			self.assertTrue(
				permissions.has_workflow_task_permission(task, "read", "manager@example.com")
			)

	def test_monitor_requires_workflow_role_and_source_permission(self):
		permissions = self.permissions()
		task = self.task()

		with (
			patch.object(permissions, "_is_workflow_monitor", return_value=True),
			patch.object(permissions, "_has_source_read_permission", return_value=True),
		):
			self.assertTrue(
				permissions.has_workflow_task_permission(task, "read", "monitor@example.com")
			)
		with (
			patch.object(permissions, "_is_workflow_monitor", return_value=True),
			patch.object(permissions, "_has_source_read_permission", return_value=False),
		):
			self.assertFalse(
				permissions.has_workflow_task_permission(task, "read", "monitor@example.com")
			)

	def test_system_manager_controls_still_require_source_permission(self):
		permissions = self.permissions()
		visible = {"workflow": "Workflow A", "reference_doctype": "Issue", "reference_name": "VISIBLE"}
		hidden = {"workflow": "Workflow B", "reference_doctype": "Issue", "reference_name": "HIDDEN"}
		with (
			patch.object(permissions.frappe, "get_roles", return_value=["System Manager"]),
			patch.object(permissions, "_is_workflow_monitor", return_value=False),
			patch.object(
				permissions, "_has_source_read_permission",
				side_effect=lambda task, _user: task["reference_name"] == "VISIBLE",
			),
		):
			can_read = permissions.get_task_read_checker("manager@example.invalid", monitored_only=True)
			self.assertTrue(can_read(visible))
			self.assertFalse(can_read(hidden))
