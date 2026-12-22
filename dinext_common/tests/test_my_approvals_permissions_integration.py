"""Exercise standard Frappe endpoints against synthetic private source records."""
import json
from collections import defaultdict
from datetime import datetime, timedelta
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.client import get, get_list
from frappe.tests.utils import FrappeTestCase

from dinext_common.workflow_approval import permissions
from dinext_common.tests.ui_test_helpers import _ensure_user, _ensure_role

PREFIX = "_Test Approval Audit "


class TestMyApprovalsStandardPermissions(FrappeTestCase):
	def setUp(self):
		super().setUp()
		frappe.local.request_cache = defaultdict(dict)
		frappe.set_user("Administrator")
		self.alice = "audit.alice@example.invalid"
		self.bob = "audit.bob@example.invalid"
		self.monitor = "audit.monitor@example.invalid"
		self.manager = "audit.manager@example.invalid"
		self.role = PREFIX + "Monitor"
		_ensure_role(self.role)
		with patch("frappe.core.doctype.user.user.ask_pass_update"):
			for user, roles in [(self.alice, []), (self.bob, []), (self.monitor, [self.role]), (self.manager, ["System Manager"])]:
				_ensure_user(user, user.split("@")[0], ["Desk User", *roles])
		self._cleanup_rows()
		self.workflow = PREFIX + "Workflow"
		self._insert_workflow(self.workflow)
		frappe.get_doc({"doctype": "Has Role", "parent": self.workflow, "parenttype": "Workflow",
			"parentfield": "custom_approval_monitor_roles", "role": self.role}).db_insert()
		self.source = frappe.get_doc({"doctype": "Note", "name": PREFIX + "Private",
			"title": PREFIX + "Private", "owner": self.alice, "public": 0, "content": "Private source"})
		self.source.db_insert()
		frappe.db.set_value("Note", self.source.name, "owner", self.alice)
		self.task = frappe.get_doc({"doctype": "Workflow Task", "name": PREFIX + "Task",
			"approver": self.alice, "user": self.alice, "owner": self.alice,
			"doc": "Note", "wt_docname": self.source.name,
			"reference_doctype": "Note", "reference_name": self.source.name, "workflow": self.workflow,
			"round_manifest": json.dumps({"transitions": []}), "vote_comment": "Private decision",
			"source_title": "Private source snapshot", "approval_round_id": PREFIX + "Round",
			"status": "Working", "round_status": "Open"})
		self.task.insert(ignore_permissions=True)
		self._add_target(self.task.name, "Closed")

	def _insert_workflow(self, name):
		last_order = frappe.db.get_value(
			"Workflow", {"document_type": "Note"}, "custom_selection_order",
			order_by="custom_selection_order desc",
		)
		frappe.get_doc({
			"doctype": "Workflow", "name": name, "workflow_name": name, "document_type": "Note",
			"custom_selection_order": (last_order or 0) + 1,
		}).db_insert()
		for target, optional in (("Closed", 0), ("Open", 1)):
			frappe.get_doc({
				"doctype": "Workflow Document State", "parent": name, "parenttype": "Workflow",
				"parentfield": "states", "state": target, "is_optional_state": optional,
			}).db_insert()

	def _add_target(self, task, target):
		frappe.get_doc({
			"doctype": "Available Workflow Transitions", "parent": task, "parenttype": "Workflow Task",
			"parentfield": "available_workflow_transitions", "next_state": target, "action": target,
		}).db_insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup_rows()
		super().tearDown()

	def _cleanup_rows(self):
		frappe.db.delete("User Permission", {"user": ["in", [self.alice, self.bob, self.monitor, self.manager]]})
		for user in (self.alice, self.bob, self.monitor, self.manager):
			frappe.cache.hdel("user_permissions", user)
		frappe.db.delete("DocShare", {"share_name": ["like", PREFIX + "%"]})
		frappe.db.delete("Workflow Action Permitted Role", {"parent": ["like", PREFIX + "%"]})
		frappe.db.delete("Workflow Action", {"name": ["like", PREFIX + "%"]})
		frappe.db.delete("Available Workflow Transitions", {"parent": ["like", PREFIX + "%"], "parenttype": "Workflow Task"})
		frappe.db.delete("Workflow Task", {"name": ["like", PREFIX + "%"]})
		for doctype in ("Workflow Document Context", "Workflow Process"):
			frappe.db.delete(doctype, {"reference_doctype": "Note", "reference_name": ["like", PREFIX + "%"]})
		frappe.db.delete("Note", {"name": ["like", PREFIX + "%"]})
		frappe.db.delete("Has Role", {"parent": PREFIX + "Workflow", "parenttype": "Workflow"})
		frappe.db.delete("Workflow Document State", {"parent": ["like", PREFIX + "%"], "parenttype": "Workflow"})
		frappe.db.delete("Workflow", {"name": ["like", PREFIX + "%"]})

	def _visible(self, user):
		frappe.set_user(user)
		return get_list("Workflow Task", filters={"name": self.task.name}, fields=["name", "vote_comment"])

	def _assert_denied(self, user):
		self.assertEqual(self._visible(user), [])
		with self.assertRaises(frappe.PermissionError):
			get("Workflow Task", self.task.name)

	def test_standard_direct_and_list_deny_foreign_source_and_assignment(self):
		self.assertEqual([row.name for row in self._visible(self.alice)], [self.task.name])
		self.assertEqual(get("Workflow Task", self.task.name)["vote_comment"], "Private decision")
		self._assert_denied(self.bob)
		self._assert_denied(self.monitor)
		self._assert_denied(self.manager)

	def test_source_share_grants_monitor_read_but_task_share_does_not_bypass_policy(self):
		with self.assertRaises(frappe.PermissionError):
			frappe.share.add_docshare(
				"Workflow Task", self.task.name, self.bob, read=1, write=1,
				flags={"ignore_share_permission": True},
			)
		self._assert_denied(self.bob)
		frappe.set_user("Administrator")
		frappe.share.add("Note", self.source.name, self.monitor, read=1)
		self.assertEqual([row.name for row in self._visible(self.monitor)], [self.task.name])
		self.assertEqual(get("Workflow Task", self.task.name)["name"], self.task.name)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc("Workflow Task", self.task.name).check_permission("write")
		frappe.set_user("Administrator")
		frappe.share.remove("Note", self.source.name, self.monitor)
		self._assert_denied(self.monitor)

	def test_standard_workflow_action_access_follows_task_and_source(self):
		from frappe.model.db_query import DatabaseQuery

		projected, stock = PREFIX + "Projected Action", PREFIX + "Stock Action"
		for name, task_name, role in [
			(projected, self.task.name, "Desk User"), (stock, None, "System Manager"),
		]:
			frappe.get_doc({
				"doctype": "Workflow Action", "name": name, "status": "Open", "user": self.monitor,
				"reference_doctype": "Note", "reference_name": self.source.name, "custom_workflow_task": task_name,
			}).db_insert()
			frappe.get_doc({
				"doctype": "Workflow Action Permitted Role", "parent": name,
				"parenttype": "Workflow Action", "parentfield": "permitted_roles", "role": role,
			}).db_insert()

		def visible_actions():
			return {row.name for row in get_list(
				"Workflow Action", filters={"name": ("in", [projected, stock])}, fields=["name"],
			)}

		with patch.object(DatabaseQuery, "get_final_permission_query_conditions", return_value="", create=True):
			frappe.set_user(self.monitor)
			self.assertEqual(visible_actions(), {stock})
			for name in (projected, stock):
				with self.assertRaises(frappe.PermissionError):
					get("Workflow Action", name)

			frappe.set_user("Administrator")
			with self.assertRaises(frappe.PermissionError):
				frappe.share.add_docshare(
					"Workflow Action", projected, self.monitor, read=1,
					flags={"ignore_share_permission": True},
				)
			frappe.share.add("Workflow Action", stock, self.monitor, read=1)
			frappe.share.add("Note", self.source.name, self.monitor, read=1)
			frappe.set_user(self.monitor)
			self.assertEqual(visible_actions(), {projected, stock})
			self.assertEqual(get("Workflow Action", projected)["name"], projected)
			self.assertEqual(get("Workflow Action", stock)["name"], stock)

			frappe.set_user("Administrator")
			frappe.share.remove("Note", self.source.name, self.monitor)
			frappe.get_doc({
				"doctype": "DocShare", "share_doctype": "Workflow Action", "share_name": projected,
				"user": self.monitor, "read": 1,
			}).db_insert()
			frappe.local.request_cache = defaultdict(dict)
			frappe.set_user(self.monitor)
			with self.assertRaises(permissions.WorkflowReadBlocked):
				visible_actions()
			with self.assertRaises(permissions.WorkflowReadBlocked):
				get("Workflow Action", projected)
			self.assertEqual(get("Workflow Action", stock)["name"], stock)

	def test_monitor_role_is_specific_to_workflow_and_archive_is_specific_to_approver(self):
		frappe.db.set_value("Note", self.source.name, "public", 1)
		self.assertEqual(len(self._visible(self.monitor)), 1)
		frappe.set_user("Administrator")
		frappe.db.set_value("Workflow Task", self.task.name, "workflow", PREFIX + "Other")
		self._assert_denied(self.monitor)
		frappe.set_user("Administrator")
		frappe.db.set_value("Workflow Task", self.task.name, "source_deleted_at", frappe.utils.now_datetime())
		self.assertEqual(len(self._visible(self.alice)), 1)
		self.assertEqual(len(self._visible(self.manager)), 1)
		self._assert_denied(self.bob)
		self._assert_denied(self.monitor)

	def test_explicit_user_source_check_preserves_active_session(self):
		frappe.set_user(self.bob)
		sid = frappe.session.sid
		self.assertTrue(permissions._has_source_read_permission(self.task, self.alice))
		self.assertEqual(frappe.session.user, self.bob)
		self.assertEqual(frappe.session.sid, sid)

	def test_optional_tasks_extend_reports_without_extending_source_access(self):
		from dinext_common.dinext_common.report.my_approvals import my_approvals
		from dinext_common.workflow_approval.api import get_monitoring_rows
		from dinext_common.workflow_approval.scenarios import service

		key = service.source_key(self.source)
		process = PREFIX + "Active process"
		source_fields = {
			"reference_doctype": "Note", "reference_name": self.source.name,
			"source_created_at": self.source.creation,
		}
		frappe.get_doc({
			"doctype": service.PROCESS, "name": process, **source_fields, "source_key": key,
			"active_source_key": key, "workflow": self.workflow, "status": "Running",
			"initial_state": "Open", "current_state": "Open",
		}).db_insert()
		frappe.get_doc({
			"doctype": service.CONTEXT, "name": key, **source_fields, "active_process": process,
		}).db_insert()
		frappe.db.set_value("Workflow Task", self.task.name, {
			"workflow_process": process, "source_created_at": self.source.creation, "workflow_state": "Open",
		})
		self._add_target(self.task.name, "Open")
		optional_tasks = []
		for actor, suffix, round_id in (
			(self.alice, "Optional personal task", PREFIX + "Optional round"),
			(self.bob, "Optional round participant", self.task.approval_round_id),
		):
			name = PREFIX + suffix
			frappe.get_doc({
				"doctype": "Workflow Task", "name": name, "workflow": self.workflow,
				**source_fields, "workflow_process": process, "workflow_state": "Open",
				"approver": actor, "user": actor, "status": "Working",
				"round_status": "Open", "approval_round_id": round_id, "round_manifest": "{}",
			}).db_insert()
			self._add_target(name, "Open")
			optional_tasks.append(name)

		filters = {"workflow": self.workflow}
		include_optional = {**filters, "include_optional_transitions": "1"}
		frappe.set_user(self.alice)
		self.assertEqual([row.name for row in my_approvals.execute(filters)[1]], [self.task.name])
		self.assertCountEqual(
			[row.name for row in my_approvals.execute(include_optional)[1]], [self.task.name, optional_tasks[0]]
		)
		frappe.set_user(self.bob)
		self.assertEqual(my_approvals.execute(include_optional)[1], [])
		frappe.set_user(self.monitor)
		self.assertEqual(get_monitoring_rows(include_optional), [])

		frappe.set_user("Administrator")
		frappe.share.add("Note", self.source.name, self.monitor, read=1)
		frappe.set_user(self.monitor)
		rows = get_monitoring_rows(filters)
		self.assertEqual([(row.approval_round_id, row.active_task_count, row.pending_approvers) for row in rows],
			[(self.task.approval_round_id, 1, self.alice)])
		rows = {row.approval_round_id: row for row in get_monitoring_rows(include_optional)}
		self.assertEqual(len(rows), 2)
		self.assertEqual(rows[self.task.approval_round_id].active_task_count, 2)

	def test_queue_card_drilldown_shows_every_matching_task(self):
		from dinext_common.dinext_common.report.my_approvals import my_approvals
		from dinext_common.workflow_approval import api
		from dinext_common.workflow_approval.scenarios import service

		frappe.db.set_value("Workflow Task", self.task.name, "status", "Completed")
		expected = []
		for index, (owner, target) in enumerate([(self.alice, "Closed")] * 120 + [
			(self.alice, "Open"), (self.bob, "Closed"),
		]):
			name = PREFIX + f"Queue Source {index}"
			note = frappe.get_doc({"doctype": "Note", "name": name, "title": name, "owner": owner, "public": 0})
			note.db_insert()
			frappe.db.set_value("Note", name, "owner", owner)
			source = {"reference_doctype": "Note", "reference_name": name, "source_created_at": note.creation}
			key = service.source_key(note)
			process = PREFIX + f"Queue Process {index}"
			frappe.get_doc({
				"doctype": service.PROCESS, "name": process, **source, "source_key": key, "active_source_key": key,
				"workflow": self.workflow, "status": "Running", "initial_state": "Open", "current_state": "Open",
			}).db_insert()
			frappe.get_doc({
				"doctype": service.CONTEXT, "name": key, **source, "active_process": process,
			}).db_insert()
			task_name = PREFIX + f"Queue Task {index}"
			frappe.get_doc({
				"doctype": "Workflow Task", "name": task_name, **source, "workflow": self.workflow,
				"workflow_process": process, "workflow_state": "Open", "approval_round_id": task_name,
				"round_manifest": "{}", "status": "Working", "round_status": "Open",
				"approver": self.alice, "user": self.alice,
			}).db_insert()
			self._add_target(task_name, target)
			if owner == self.alice and target == "Closed":
				expected.append(task_name)

		frappe.set_user(self.alice)
		card = api.open_approval_count({"workflow": self.workflow})
		self.assertEqual(card["value"], len(expected))
		for options in (card["route_options"], {**card["route_options"], "queue_page": 2}):
			with self.subTest(options=options):
				_, rows, _, chart = my_approvals.execute(options)
				self.assertCountEqual([row.name for row in rows], expected)
				self.assertEqual(chart["data"]["datasets"][0]["values"], [card["value"]])
		_, rows, _, chart = my_approvals.execute({**card["route_options"], "include_optional_transitions": 1})
		self.assertCountEqual([row.name for row in rows], [*expected, PREFIX + "Queue Task 120"])
		self.assertEqual(chart["data"]["datasets"][0]["values"], [card["value"] + 1])

	def test_control_card_and_drilldown_share_rolling_timestamp_boundary(self):
		from dinext_common.workflow_approval import api
		from dinext_common.dinext_common.report.approval_duration import approval_duration

		frappe.share.add("Note", self.source.name, self.monitor, read=1)
		now = datetime(2026, 11, 7, 13, 15, 42)
		cutoff = now - timedelta(days=30)
		for index, stamp in enumerate([cutoff - timedelta(seconds=1), cutoff, cutoff + timedelta(seconds=1)]):
			name = PREFIX + f"Boundary-{index}"
			frappe.db.delete("Workflow Task", {"name": name})
			frappe.get_doc({"doctype": "Workflow Task", "name": name,
				"doc": "Note", "wt_docname": self.source.name, "reference_doctype": "Note",
				"reference_name": self.source.name, "workflow": self.workflow,
				"approver": self.alice, "user": self.alice, "status": "Completed",
				"completion_source": "Manual", "completed_at": stamp, "creation": stamp,
				"round_status": "Transitioned", "approval_round_id": name, "round_manifest": "{}"}).db_insert()
			self._add_target(name, "Closed")
		frappe.set_user(self.monitor)
		with patch.object(api, "now_datetime", return_value=now), patch.object(approval_duration, "now_datetime", return_value=now):
			card = api.control_decision_count()
			rows = approval_duration.execute(card["route_options"])[1]
		self.assertEqual(card["value"], 2)
		self.assertEqual(sum(row["manual_count"] for row in rows), 2)

	def test_monitoring_analytics_include_authorized_tasks_beyond_former_limit(self):
		from dinext_common.dinext_common.report.approval_duration import approval_duration
		from dinext_common.dinext_common.report.approval_load import approval_load
		from dinext_common.dinext_common.report.approval_monitoring import approval_monitoring
		from dinext_common.workflow_approval import api
		from dinext_common.workflow_approval.scenarios import service

		frappe.share.add("Note", self.source.name, self.monitor, read=1)
		stamp = datetime(2026, 1, 1)
		source = {"reference_doctype": "Note", "reference_name": self.source.name, "source_created_at": self.source.creation}
		key = service.source_key(self.source)
		process = PREFIX + "Large monitoring process"
		frappe.get_doc({
			"doctype": service.PROCESS, "name": process, **source, "source_key": key, "active_source_key": key,
			"workflow": self.workflow, "status": "Running", "initial_state": "Open", "current_state": "Open",
		}).db_insert()
		frappe.get_doc({"doctype": service.CONTEXT, "name": key, **source, "active_process": process}).db_insert()
		frappe.db.set_value("Workflow Task", self.task.name, "round_status", "Transitioned")
		first_round, last_round = PREFIX + "First round", PREFIX + "Last round"
		task_names = [PREFIX + f"Large Task {index:05d}" for index in range(10_001)]
		frappe.db.bulk_insert(
			"Workflow Task",
			fields=["name", "creation", "modified", "workflow", "workflow_process", *source,
				"approval_round_id", "approver", "user", "status", "round_status", "round_manifest"],
			values=(
				(name, stamp, stamp, self.workflow, process, *source.values(),
					last_round if index == 10_000 else first_round, self.alice, self.alice, "Working", "Open", "{}")
				for index, name in enumerate(task_names)
			),
			chunk_size=500,
		)
		frappe.db.bulk_insert(
			"Available Workflow Transitions",
			fields=["name", "parent", "parenttype", "parentfield", "next_state", "action"],
			values=((name, name, "Workflow Task", "available_workflow_transitions", "Closed", "Close") for name in task_names),
			chunk_size=500,
		)
		frappe.set_user(self.monitor)
		scope = {"workflow": self.workflow, "reference_doctype": "Note"}
		card = api.open_control_round_count(scope)
		rows = approval_monitoring.execute(card["route_options"])[1]
		self.assertEqual(card["value"], 2)
		self.assertEqual([(row.approval_round_id, row.active_task_count) for row in rows], [
			(first_round, 10_000), (last_round, 1),
		])
		self.assertEqual(approval_load.execute(scope)[1][0]["open_tasks"], 10_001)
		self.assertEqual(approval_duration.execute({**scope, "chart": "Open rounds"})[3]["data"]["datasets"][0]["values"], [2])
		self.assertEqual([row.approval_round_id for row in api.get_monitoring_rows(scope, limit=1)], [first_round])

	def test_linked_user_permission_and_task_share_cannot_restore_denied_list_row(self):
		frappe.get_doc({"doctype": "User Permission", "user": self.bob,
			"allow": "Workflow", "for_value": self.workflow,
			"apply_to_all_doctypes": 0, "applicable_for": "Workflow Task"}).insert(ignore_permissions=True)
		self._add_conflicting_share()
		self._assert_conflicting_share_denied()
		# Explicit trusted queries remain available to internal audit services.
		self.assertEqual([row.name for row in frappe.get_all("Workflow Task",
			filters={"name": self.task.name}, fields=["name"])], [self.task.name])

	def test_task_policy_preserves_standard_linked_user_constraints(self):
		other = PREFIX + "Other Workflow"
		frappe.db.delete("Workflow", {"name": other})
		self._insert_workflow(other)
		frappe.get_doc({"doctype": "User Permission", "user": self.alice,
			"allow": "Workflow", "for_value": other,
			"apply_to_all_doctypes": 0, "applicable_for": "Workflow Task"}).insert(ignore_permissions=True)
		self._assert_denied(self.alice)

	def test_unrelated_note_permissions_keep_standard_behavior(self):
		frappe.share.add("Note", self.source.name, self.bob, read=1)
		frappe.set_user(self.bob)
		self.assertEqual(get("Note", self.source.name)["name"], self.source.name)
		# Core Note's owner/public list hook excludes a private shared note
		# when no owner/User Permission constraint requests share expansion.
		self.assertEqual(get_list("Note", filters={"name": self.source.name}, fields=["name"]), [])
		frappe.set_user("Administrator")
		frappe.db.set_value("Note", self.source.name, "public", 1)
		frappe.set_user(self.bob)
		self.assertEqual([row.name for row in get_list("Note",
			filters={"name": self.source.name}, fields=["name"])], [self.source.name])

	@contextmanager
	def _task_role_constraint(self, *, owner_only=False):
		# Other installed apps also ship Task Custom DocPerm rows. Appending a
		# narrow grant cannot override those broad grants, so replace the full
		# fixture layer temporarily and restore every original DB value.
		columns = frappe.db.get_table_columns("Custom DocPerm")
		original = frappe.get_all("Custom DocPerm", filters={"parent": "Workflow Task"},
			fields=columns, as_list=True)
		created = []
		frappe.db.delete("Custom DocPerm", {"parent": "Workflow Task"})
		try:
			roles = [("System Manager", False)]
			if owner_only:
				roles.append(("All", True))
			for role, if_owner in roles:
				permission = frappe.get_doc({"doctype": "Custom DocPerm", "parent": "Workflow Task",
					"parenttype": "DocType", "parentfield": "permissions", "role": role,
					"read": 1, "if_owner": int(if_owner), "permlevel": 0})
				permission.db_insert()
				created.append(permission.name)
			frappe.clear_cache(doctype="Workflow Task")
			yield
		finally:
			frappe.db.delete("Custom DocPerm", {"name": ["in", created]})
			if original:
				frappe.db.bulk_insert("Custom DocPerm", fields=columns, values=original)
			frappe.clear_cache(doctype="Workflow Task")

	def test_owner_constraint_and_task_share_do_not_restore_denied_row(self):
		self._add_conflicting_share()
		with self._task_role_constraint(owner_only=True):
			from frappe.model.db_query import requires_owner_constraint

			frappe.set_user(self.bob)
			self.assertTrue(requires_owner_constraint(frappe.permissions.get_role_permissions(
				frappe.get_meta("Workflow Task"), user=self.bob
			)))
			self._assert_conflicting_share_denied()

	def test_only_shared_task_still_requires_approval_policy(self):
		self._add_conflicting_share()
		with self._task_role_constraint():
			frappe.set_user(self.bob)
			self.assertFalse(frappe.permissions.get_role_permissions(
				frappe.get_meta("Workflow Task"), user=self.bob
			).get("read"))
			self._assert_conflicting_share_denied()

	def _add_conflicting_share(self):
		# Seed pre-existing rows without invoking the new grant validator.
		frappe.get_doc({
			"doctype": "DocShare", "share_doctype": "Workflow Task", "share_name": self.task.name,
			"user": self.bob, "read": 1,
		}).db_insert()

	def _assert_conflicting_share_denied(self):
		with self.assertRaises(permissions.WorkflowReadBlocked):
			self._visible(self.bob)
		with self.assertRaises(permissions.WorkflowReadBlocked):
			get("Workflow Task", self.task.name)

	def test_conflicting_share_closed_with_a_custom_permission_hook(self):
		if "doctype_permission" not in frappe.get_installed_apps():
			self.skipTest("DocType Permission is optional")
		from doctype_permission.doctype_permission import utils

		self._add_conflicting_share()
		frappe.set_user(self.bob)
		with patch.object(utils, "get_doctype_permission_map", return_value={"Workflow Task": []}):
			self._assert_conflicting_share_denied()
		with (
			patch.object(utils, "get_doctype_permission_map", return_value={"Workflow Task": ["Test Rule"]}),
			patch.object(utils, "get_doctype_permission", return_value=""),
		):
			with self.assertRaises(permissions.WorkflowReadBlocked):
				frappe.has_permission("Workflow Task", doc=self.task.name, user=self.bob)

	def test_child_search_uses_the_parent_policy(self):
		from dinext_common.workflow_approval import desk_access

		child = frappe.get_doc({
			"doctype": "Available Workflow Transitions", "parent": self.task.name,
			"parenttype": "Workflow Task", "parentfield": "available_workflow_transitions",
			"action": "Approve", "next_state": "Approved",
		})
		child.db_insert()
		for user, expected in ((self.alice, [child.name]), (self.bob, [])):
			frappe.set_user(user)
			rows = desk_access.search_widget(
				"Available Workflow Transitions", "Approve", filters={"parent": self.task.name},
				ignore_user_permissions=True,
			)
			self.assertEqual([row[0] for row in rows], expected)

	def test_standard_task_list_enforces_permissions_without_final_platform_capability(self):
		from frappe.model.db_query import DatabaseQuery

		with (
			patch.object(DatabaseQuery, "final_permission_query_conditions_version", 0, create=True),
			patch.object(DatabaseQuery, "get_final_permission_query_conditions", return_value="", create=True),
		):
			self.assertEqual([row.name for row in self._visible(self.alice)], [self.task.name])
			self._assert_denied(self.bob)
			frappe.set_user("Administrator")
			self._add_conflicting_share()
			frappe.local.request_cache = defaultdict(dict)
			self._assert_conflicting_share_denied()

	def test_monitoring_card_lookup_follows_the_method_for_copied_cards(self):
		from dinext_common.workflow_approval import desk_access

		name = PREFIX + "Copied monitoring card"
		card = frappe.get_doc({
			"doctype": "Number Card", "name": name, "label": name, "type": "Custom",
			"method": "dinext_common.workflow_approval.api.open_control_round_count",
			"document_type": "Workflow Task",
		})
		card.insert(ignore_permissions=True)
		for user, expected in ((self.bob, []), (self.monitor, [name])):
			frappe.set_user(user)
			rows = desk_access.get_cards_for_user("Number Card", name, "name", 0, 10, {})
			self.assertEqual([row[0] for row in rows], expected)
			with (
				patch("frappe.desk.doctype.number_card.number_card.get_doctypes_with_read", return_value=["Workflow Task"]),
				patch("frappe.desk.doctype.number_card.number_card.get_allowed_report_names", return_value=["My Approvals"]),
			):
				self.assertEqual(frappe.get_list("Number Card", filters={"name": name}, pluck="name"), expected)

	def test_card_list_preserves_native_doctype_permissions(self):
		name = PREFIX + "Native restricted card"
		frappe.get_doc({
			"doctype": "Number Card", "name": name, "label": name, "type": "Custom",
			"method": "frappe.ping", "is_public": 1, "document_type": "User", "module": "Dinext Common",
		}).insert(ignore_permissions=True)
		frappe.set_user(self.bob)
		with (
			patch("frappe.desk.doctype.number_card.number_card.get_doctypes_with_read", return_value=["Workflow Task"]),
			patch("frappe.desk.doctype.number_card.number_card.get_allowed_report_names", return_value=["My Approvals"]),
		):
			self.assertEqual(frappe.get_list("Number Card", filters={"name": name}, pluck="name"), [])

	def test_upgrade_removes_queue_page_and_keeps_other_report_filters(self):
		from dinext_common.workflow_approval.metadata import _upgrade_approval_report_filters

		report = frappe.get_doc("Report", "My Approvals")
		checkpoint = "approval_queue_page_filter"
		frappe.db.savepoint(checkpoint)
		try:
			if not any(row.fieldname == "queue_page" for row in report.filters):
				report.append("filters", {
					"fieldname": "queue_page", "fieldtype": "Int", "default": "1", "label": "Queue page",
				}).db_insert()
			remaining = {row.fieldname: row.name for row in report.filters if row.fieldname != "queue_page"}
			_upgrade_approval_report_filters()
			_upgrade_approval_report_filters()
			updated = frappe.get_doc("Report", report.name)
			self.assertNotIn("queue_page", [row.fieldname for row in updated.filters])
			self.assertEqual({row.fieldname: row.name for row in updated.filters if row.fieldname in remaining}, remaining)
		finally:
			frappe.db.rollback(save_point=checkpoint)
			frappe.clear_document_cache("Report", report.name)

	def test_existing_queue_link_filter_is_upgraded_without_setup_permissions(self):
		from dinext_common.workflow_approval.metadata import _upgrade_approval_report_filters

		report = frappe.get_doc("Report", "My Approvals")
		action = next(row for row in report.filters if row.fieldname == "action")
		previous = {"fieldtype": action.fieldtype, "options": action.options}
		try:
			frappe.db.set_value("Report Filter", action.name,
				{"fieldtype": "Link", "options": "Workflow Action Master"})
			frappe.clear_document_cache("Report", report.name)
			_upgrade_approval_report_filters()
			_upgrade_approval_report_filters()
			current = frappe.db.get_value("Report Filter", action.name, ["fieldtype", "options"], as_dict=True)
			self.assertEqual(current.fieldtype, "Data")
			self.assertFalse(current.options)
			self.assertEqual(frappe.db.count("Report Filter", {"parent": report.name, "fieldname": "action"}), 1)
		finally:
			frappe.db.set_value("Report Filter", action.name, previous)
			frappe.clear_document_cache("Report", report.name)
