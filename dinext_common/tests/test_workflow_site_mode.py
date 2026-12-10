import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from dinext_common import boot
from dinext_common.workflow_approval import lifecycle, migration
from dinext_common.workflow_approval.scenarios import api, service


class TestWorkflowSiteMode(unittest.TestCase):
	def test_server_and_desk_agree_on_site_mode(self):
		key = "enable_parallel_workflow_approval"
		for config, enabled in (
			({}, True), ({key: 1}, True), ({key: 0}, False), ({key: False}, True), ({key: "0"}, True),
		):
			with (
				self.subTest(config=config),
				patch.object(frappe, "conf", config),
				patch.object(boot, "workflow_action_icons", return_value={}),
				patch.object(boot, "workflow_state_styles", return_value={}),
			):
				bootinfo = frappe._dict()
				boot.extend_bootinfo(bootinfo)
				self.assertIs(lifecycle.is_engine_enabled(), enabled)
				self.assertIs(bootinfo.enable_parallel_workflow_approval, enabled)

	def test_cutover_leaves_site_mode_unchanged(self):
		for values in ({}, {"enable_parallel_workflow_approval": 0}, {"enable_parallel_workflow_approval": 1}):
			config = frappe._dict(values)
			with (
				self.subTest(values=values),
				patch.object(frappe, "local", SimpleNamespace(conf=config)),
				patch("frappe.installer.update_site_config") as save_setting,
			):
				receipt = migration._phase_enable_engine("backup", {})
				self.assertEqual(config, values)
				save_setting.assert_called_once_with("parallel_workflow_cutover_receipt", receipt)

	def test_only_the_site_can_opt_out_when_the_bench_has_an_inherited_zero(self):
		key = "enable_parallel_workflow_approval"
		with (
			patch.object(frappe, "conf", {key: 0}),
			patch.object(frappe, "local", SimpleNamespace(sites_path="sites")),
			patch.object(frappe, "get_common_site_config", return_value={key: 0}),
			patch.object(frappe, "get_site_path", return_value="sites/example/site_config.json"),
			patch.object(frappe, "get_file_json", side_effect=[{}, {key: 0}]),
		):
			self.assertTrue(lifecycle.is_engine_enabled())
			self.assertFalse(lifecycle.is_engine_enabled())

	def test_opt_out_leaves_parallel_notifications_paused(self):
		from dinext_common.workflow_approval import notifications
		from dinext_common.workflow_approval.deadlines import delivery

		with (
			patch.object(frappe, "conf", {"enable_parallel_workflow_approval": 0}),
			patch.object(frappe, "get_all") as get_all,
			patch.object(frappe, "get_doc") as get_doc,
		):
			notifications.dispatch_due_notifications()
			notifications.send_immediate_notification("pending-task")
			delivery.dispatch_due_deadlines()

		get_all.assert_not_called()
		get_doc.assert_not_called()

	def test_native_catalog_omits_disabled_definitions(self):
		inactive = frappe._dict(name="Disabled first", is_active=0)
		active = frappe._dict(name="Active second", is_active=1)
		with (
			patch.object(lifecycle, "is_engine_enabled", return_value=False) as enabled,
			patch.object(service, "workflow_records", return_value=[inactive, active]),
			patch.object(api, "_presentation", side_effect=lambda row: {
				"name": row.name, "states": [], "transitions": [],
			}),
		):
			self.assertEqual([row.name for row in api.workflow_catalog("Example")], [active.name])
			enabled.return_value = True
			self.assertEqual([row.name for row in api.workflow_catalog("Example")], [inactive.name, active.name])

	def test_existing_workflow_states_follow_the_native_and_upgrade_rules(self):
		cases = (
			(False, "", "Done", "PREVIOUS", 0, "Done", False),
			(False, "", "Review", None, 0, "Review", True),
			(False, "doc.name == 'EX-1'", "Done", "PREVIOUS", 0, "Waiting", True),
			(True, "", "Done", "PREVIOUS", 0, "Waiting", True),
			(True, "", "Done", None, 0, "Done", False),
			(True, "", "Done", None, 1, "Done", False),
			(True, "", "Review", None, 0, "Review", True),
		)
		for enabled, activation, saved_state, previous, docstatus, expected_state, prepare in cases:
			with self.subTest(
				enabled=enabled, activation=activation, saved_state=saved_state, previous=previous, docstatus=docstatus,
			):
				source = frappe._dict(
					doctype="Example", name="EX-1", creation="2026-12-08", docstatus=docstatus,
					workflow_state=saved_state, flags=frappe._dict(), is_new=lambda: False,
				)
				workflow = frappe._dict(
					name="Review", modified="2026-12-08", workflow_state_field="workflow_state",
					custom_activation_condition=activation,
					states=[
						frappe._dict(state="Waiting", doc_status="0"),
						frappe._dict(state="Review", doc_status="0", update_field="subject", update_value="Changed"),
						frappe._dict(state="Done", doc_status=str(docstatus)),
					],
					transitions=[frappe._dict(state="Waiting"), frappe._dict(state="Review")],
				)
				record = frappe._dict(name="EX", last_process=previous)
				with (
					patch.object(lifecycle, "is_engine_enabled", return_value=enabled),
					patch.object(service, "supports_doctype", return_value=True),
					patch.object(service, "_lock_source"),
					patch.object(service, "_ensure_row", return_value=record),
					patch.object(service, "active_process", return_value=None),
					patch.object(service, "_legacy_active_tasks", return_value=[]),
					patch.object(service, "select_workflow", return_value=workflow),
					patch.object(service, "get_context", side_effect=lambda doc: service._context_values(doc, workflow)),
					patch.object(service, "_cascade", return_value=(None, 0)),
					patch.object(service, "_", str),
					patch.object(service, "_insert", return_value=frappe._dict(name="NEW")) as insert,
					patch.object(frappe, "get_hooks", return_value={}),
					patch.object(frappe.db, "get_value", side_effect=lambda doctype, *args, **kwargs:
						workflow.name if doctype == service.PROCESS else saved_state),
					patch.object(frappe.db, "set_value"),
				):
					result = service.ensure_context(source, persist_state=True)
				self.assertEqual(result["state"], expected_state)
				self.assertEqual(insert.called, prepare)
				if prepare:
					self.assertEqual(insert.call_args.args[1]["current_state"], expected_state)
				self.assertIsNone(source.get("subject"))
