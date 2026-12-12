import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe

from dinext_common.workflow_approval import engine


class TestWorkflowCandidateConfiguration(unittest.TestCase):
	def test_strict_threshold_keeps_only_reachable_actions_in_tasks(self):
		approve = {
			"transition_uuid": "approve", "action": "Approve", "policy": "Minimum",
			"minimum_approvals": 2, "strict_minimum": True, "eligible_approvers": ["alice@example.test"],
		}
		return_for_changes = {
			"transition_uuid": "return", "action": "Return", "policy": "Any",
			"eligible_approvers": ["alice@example.test"],
		}
		manifest, assignments = engine.build_round_manifest([approve, return_for_changes])
		self.assertEqual(manifest["transitions"][0]["threshold"], 2)
		self.assertEqual([row["action"] for row in assignments["alice@example.test"]], ["Return"])
		self.assertEqual(engine._task_transitions_from_manifest(manifest), assignments)

	def test_administrative_session_does_not_complete_another_users_task(self):
		task = SimpleNamespace(approver="alice@example.test", source_created_at=None)
		with (patch.object(frappe, "session", SimpleNamespace(user="Administrator")), patch.object(engine, "_", str)):
			with self.assertRaises(frappe.PermissionError):
				engine._cast_locked_vote(task, object(), None, None, None, None, "Form", False)

	def test_group_never_adds_members_outside_the_transition_role(self):
		from dinext_common.workflow_approval import candidates

		transition = {"custom_approver_source": "User Group", "custom_approver_group": "Project Leads"}
		with patch.object(frappe, "get_all", return_value=["alice@example.test", "bob@example.test"]) as read:
			selected = candidates.filter_approval_candidates({}, transition, {"alice@example.test", "carol@example.test"})

		self.assertEqual(selected, {"alice@example.test"})
		self.assertEqual(read.call_args.kwargs["filters"]["parent"], "Project Leads")

	def test_user_field_and_legacy_role_respect_metadata_and_membership(self):
		from dinext_common.workflow_approval import candidates

		doc = {"doctype": "Example", "reviewer": "alice", "contact": "bob"}
		role_users = {"alice", "bob"}
		fields = [
			SimpleNamespace(fieldname="reviewer", fieldtype="Link", options="User", label="Reviewer"),
			SimpleNamespace(fieldname="contact", fieldtype="Link", options="Contact", label="Contact"),
		]
		with (
			patch.object(frappe, "get_meta", return_value=SimpleNamespace(fields=fields)),
			patch.object(candidates, "_", str),
		):
			self.assertEqual(candidates.filter_approval_candidates(doc, {}, role_users), role_users)
			for field, expected in (("reviewer", {"alice"}), ("contact", set())):
				transition = {"custom_approver_source": "User Field", "custom_approver_field": field}
				self.assertEqual(candidates.filter_approval_candidates(doc, transition, role_users), expected)

	def test_provider_is_registered_for_the_doc_type_and_can_only_reduce_the_role(self):
		from dinext_common.workflow_approval import candidates

		transition = {"custom_approver_source": "Registered Source", "custom_approver_provider": "Team"}
		with (
			patch.object(candidates, "registered_sources", side_effect=lambda doctype: ["Team"] if doctype == "Example" else []),
			patch.object(candidates, "_", str),
			patch.object(engine, "domain_handler", return_value=lambda *args: ["alice", "outside"]) as handler,
		):
			self.assertEqual(candidates.filter_approval_candidates({"doctype": "Example"}, transition, {"alice", "bob"}),
				{"alice"})
			self.assertEqual(candidates.filter_approval_candidates({"doctype": "Another"}, transition, {"alice", "bob"}),
				set())
			handler.assert_called_once_with("Example", "resolve_approvers")

	def test_child_table_uses_only_metadata_approved_user_paths(self):
		from dinext_common.workflow_approval import candidates

		transition = {"custom_approver_source": "Child Table", "custom_approver_field": "reviews.assignee"}
		doc = {"doctype": "Example", "reviews": [{"assignee": "alice@example.test"}]}
		child = SimpleNamespace(fieldname="assignee", fieldtype="Link", options="User", label="Assignee")
		table = SimpleNamespace(fieldname="reviews", fieldtype="Table", options="Review Row", label="Reviews")
		with (
			patch.object(frappe, "get_meta", side_effect=[SimpleNamespace(fields=[table]), SimpleNamespace(fields=[child])]),
			patch.object(candidates, "_", str),
		):
			selected = candidates.filter_approval_candidates(doc, transition, {"alice@example.test", "carol@example.test"})

		self.assertEqual(selected, {"alice@example.test"})

	def test_self_approval_controls_assignments_for_each_candidate_source(self):
		from dinext_common.workflow_approval import candidates

		owner, reviewer = "owner@example.test", "reviewer@example.test"
		role_users = {owner, reviewer}
		reviewer_field = SimpleNamespace(fieldname="reviewer", fieldtype="Link", options="User", label="Reviewer")
		review_table = SimpleNamespace(fieldname="reviews", fieldtype="Table", options="Review Row", label="Reviews")
		fields = {"Example": [reviewer_field, review_table], "Review Row": [reviewer_field]}
		resolver = Mock(return_value=role_users)
		cases = (
			("Role", {}, None),
			("User Field", {"custom_approver_field": "reviewer"}, owner),
			("User Field", {"custom_approver_field": "reviewer"}, reviewer),
			("User Group", {"custom_approver_group": "Reviewers"}, None),
			("Child Table", {"custom_approver_field": "reviews.reviewer"}, None),
			("Registered Source", {"custom_approver_provider": "Team"}, None),
		)
		with (
			patch.object(engine, "get_users_with_role", return_value=role_users),
			patch.object(engine, "workflow_source_user", return_value=nullcontext()),
			patch.object(engine, "_has_source_read_permission", return_value=True),
			patch.object(
				engine, "domain_handler",
				side_effect=lambda doctype, operation: resolver if operation == "resolve_approvers" else None,
			),
			patch.object(frappe, "get_meta", side_effect=lambda doctype: SimpleNamespace(fields=fields[doctype])),
			patch.object(frappe, "get_all", return_value=role_users),
			patch.object(frappe, "get_hooks", return_value={"Example": ["Team"]}),
			patch.object(candidates, "_", str),
			patch.object(engine, "_", side_effect=lambda message, **kwargs: message),
		):
			for mode, settings, field_user in cases:
				for enabled in (0, 1):
					with self.subTest(mode=mode, field_user=field_user, allow_self_approval=enabled):
						doc = frappe._dict(
							doctype="Example", name="EX-1", owner=owner, reviewer=field_user,
							reviews=[{"reviewer": owner}, {"reviewer": reviewer}],
						)
						transition = frappe._dict(
							state="Open", next_state="Closed", action="Approve", allowed="Reviewer",
							condition=None, allow_self_approval=enabled, custom_approver_source=mode,
							custom_transition_uuid="self-approval", **settings,
						)
						workflow = frappe._dict(name="Review", document_type="Example", transitions=[transition])
						rows = engine._current_transitions(doc, workflow, "Open")
						expected = {field_user} if field_user else role_users.copy()
						if not enabled:
							expected.discard(owner)

						self.assertEqual(len(rows), 1)
						self.assertCountEqual(rows[0]["eligible_approvers"], expected)
						if expected:
							_, assignments = engine._round_manifest_for(doc, workflow, "Open", rows)
							self.assertEqual(set(assignments), expected)
						else:
							with self.assertRaises(engine.NoEligibleApproversError) as error:
								engine._round_manifest_for(doc, workflow, "Open", rows)
							self.assertEqual(error.exception.details["code"], "no_eligible_approvers")

	def test_live_quorum_keeps_votes_and_excludes_revoked_pending_approvers(self):
		manifest = {"transitions": [{"transition_uuid": "approve", "threshold": 2}]}
		tasks = [
			frappe._dict(name="voted", approver="alice", status="Completed", transition_uuid="approve"),
			frappe._dict(name="pending", approver="bob", status="Working"),
		]
		options = [frappe._dict(parent="pending", transition_uuid="approve")]
		with patch.object(frappe, "db", SimpleNamespace(get_values=lambda doctype, *a, **kw: (
			tasks if doctype == "Workflow Task" else options
		))):
			counts = engine._round_vote_counts("round", manifest, live_eligibility={"approve": {"alice"}})
		self.assertEqual([(row["votes"], row["remaining"]) for row in counts], [(1, 0)])

	def test_banner_counts_eligible_people_for_a_strict_quorum_without_assignments(self):
		source = frappe._dict(doctype="Example", name="EX-1")
		workflow = frappe._dict(name="Review")
		manifest, _ = engine.build_round_manifest([
			{"transition_uuid": "approve", "action": "Approve", "policy": "Minimum",
				"strict_minimum": True, "minimum_approvals": 2, "eligible_approvers": ["alice"]},
			{"transition_uuid": "return", "action": "Return", "policy": "Any",
				"eligible_approvers": ["alice"]},
		])
		task = frappe._dict(
			name="pending", workflow=workflow.name, workflow_state="Pending",
			approval_round_id="round", round_manifest=manifest,
		)
		tasks = [frappe._dict(name=task.name, approver="alice", status="Working")]
		options = [frappe._dict(parent=task.name, transition_uuid="return")]
		for eligible, people in (({"approve": {"alice"}, "return": {"alice"}}, 1), (None, 1),
				({"approve": set(), "return": {"alice"}}, 0)):
			with (
				self.subTest(eligible=eligible),
				patch.object(engine, "_live_eligibility", return_value=eligible),
				patch.object(frappe, "db", SimpleNamespace(get_values=lambda doctype, *a, **kw:
					tasks if doctype == "Workflow Task" else options)),
			):
				error = engine.round_quorum_error(source, task, workflow)
				[shortage] = error["transitions"]
				self.assertEqual((shortage["transition_uuid"], shortage["required"], shortage["available"]),
					("approve", 2, people))

	def test_a_remaining_approver_can_only_choose_reachable_live_quorums(self):
		task = frappe._dict(
			name="pending", workflow="Review", approver="alice", workflow_state="Pending", approval_round_id="round",
			round_manifest={"transitions": [
				{"transition_uuid": "approve", "threshold": 2, "action": "Approve", "next_state": "Approved", "allowed": "Reviewer"},
				{"transition_uuid": "return", "threshold": 1, "action": "Return", "next_state": "Draft", "allowed": "Reviewer"},
			]},
		)
		workflow = {"custom_recheck_approver_eligibility": 1}
		options = [frappe._dict(parent=task.name, transition_uuid=uuid) for uuid in ("approve", "return")]
		with (
			patch.object(engine, "_live_eligibility", return_value={"approve": {"alice"}, "return": {"alice"}}),
			patch.object(frappe, "db", SimpleNamespace(get_values=lambda doctype, *a, **kw:
				[frappe._dict(name=task.name, approver=task.approver, status="Working")]
				if doctype == "Workflow Task" else options)),
		):
			self.assertEqual(engine.eligible_task_transition_uuids(task, source={}, workflow=workflow), {"return"})

	def test_application_scope_rechecks_only_its_configured_transition(self):
		source = frappe._dict(doctype="Example")
		task = frappe._dict(
			workflow="Review", approver="alice", workflow_state="Pending",
		)
		workflow = frappe._dict(name="Review", document_type="Example", transitions=[
			frappe._dict(state="Pending", custom_transition_uuid="return"),
			frappe._dict(state="Pending", custom_transition_uuid="approve"),
		])
		with (
			patch.object(engine, "domain_handler", side_effect=lambda _doctype, operation:
				(lambda row: row.custom_transition_uuid == "return")
				if operation == "recheck_transition_candidates" else None),
			patch.object(engine, "_eligible_approvers", return_value=[]) as resolve,
		):
			self.assertEqual(engine._live_eligibility(source, workflow, "Pending"), {"return": set()})
			self.assertEqual(engine.eligible_task_transition_uuids(task, source=source, workflow=workflow), {"approve"})
		self.assertEqual([call.args[1].custom_transition_uuid for call in resolve.call_args_list], ["return", "return"])

	def test_no_current_management_candidate_does_not_block_a_healthy_approval(self):
		source = frappe._dict(doctype="Example")
		workflow = frappe._dict(name="Review", document_type="Example", transitions=[
			frappe._dict(state="Pending", custom_transition_uuid="return"),
			frappe._dict(state="Pending", custom_transition_uuid="approve"),
		])
		with (
			patch.object(engine, "domain_handler", side_effect=lambda _doctype, operation:
				(lambda row: row.custom_transition_uuid == "return")
				if operation == "recheck_transition_candidates" else None),
			patch.object(engine, "_eligible_approvers", side_effect=lambda doc, row:
				[] if row.custom_transition_uuid == "return" else ["alice"]),
			patch.object(engine, "_transition_dict", side_effect=lambda row:
				{"transition_uuid": row.custom_transition_uuid, "policy": "Any"}),
		):
			self.assertEqual(engine._current_transitions(source, workflow, "Pending"), [
				{"transition_uuid": "approve", "policy": "Any", "eligible_approvers": ["alice"]},
			])

	def test_migration_amendment_repairs_tasks_without_executing_a_transition(self):
		doc = frappe._dict(doctype="Example")
		active = frappe._dict(approval_round_id="round")
		transition = {"transition_uuid": "submit"}
		with (
			patch.object(engine, "_current_transitions", return_value=[transition]),
			patch.object(engine, "_round_manifest_for", return_value=({}, {})),
			patch.object(engine, "_parse_manifest", return_value={}),
			patch.object(engine, "_set_round_values"),
			patch.object(frappe, "get_all", return_value=[]),
			patch.object(engine, "_repair_open_round_tasks") as repair,
			patch.object(engine, "_round_vote_counts") as count,
			patch.object(engine, "_finalize_round") as finalize,
		):
			self.assertFalse(engine._amend_open_round(
				doc, active, {}, "Editing",
				{"add": [transition], "keep": [], "dropped": []}, apply_automatic=False,
			))
		repair.assert_called_once()
		count.assert_not_called()
		finalize.assert_not_called()

	def test_preparing_a_conditional_legacy_position_resumes_its_saved_state(self):
		from dinext_common.workflow_approval.scenarios import service

		doc = frappe._dict(doctype="Example", name="EX-1", status="Reviewed", docstatus=0,
			creation="2026-12-01", is_new=lambda: False, flags=frappe._dict())
		workflow = frappe._dict(name="Conditional route", workflow_state_field="status",
			custom_activation_condition="doc.category == 'Timesheet'", states=[
				frappe._dict(state="Editing", doc_status="0", update_field="mileage", update_value=0),
				frappe._dict(state="Reviewed", doc_status="0", update_field="mileage", update_value=3),
			])
		database = SimpleNamespace(get_value=lambda *args, **kwargs: "Reviewed", set_value=Mock())
		with (
			patch.object(service, "supports_doctype", return_value=True),
			patch.object(service, "_lock_source"),
			patch.object(service, "_ensure_row", return_value=frappe._dict(name="context")),
			patch.object(service, "active_process", return_value=None),
			patch.object(service, "_legacy_active_tasks", return_value=[]),
			patch.object(service, "select_workflow", return_value=workflow),
			patch.object(service, "is_terminal", return_value=False),
			patch.object(service, "_keeps_terminal_state", return_value=False),
			patch.object(service, "_cascade", return_value=("cascade", 0)),
			patch.object(service, "_insert", return_value=frappe._dict(name="process")) as insert,
			patch.object(service, "get_context", return_value={"process_id": "process"}),
			patch.object(frappe, "db", database),
		):
			service.ensure_context(doc, persist_state=True, preserve_stored_state=True)
		self.assertEqual(insert.call_args.args[1]["current_state"], "Reviewed")
		self.assertEqual(doc.status, "Reviewed")
		self.assertNotIn("mileage", doc)
		self.assertFalse(any(call.args[0] == doc.doctype for call in database.set_value.call_args_list))
