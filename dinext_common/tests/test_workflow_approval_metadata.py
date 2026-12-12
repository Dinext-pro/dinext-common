import json
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


APP_ROOT = Path(__file__).resolve().parents[1]


def app_package(app):
	return Path(find_spec(app).origin).parent


class TestWorkflowApprovalMetadata(unittest.TestCase):
	def metadata(self):
		try:
			from dinext_common.workflow_approval import metadata
		except (ImportError, ModuleNotFoundError) as exc:
			self.fail(f"workflow approval metadata module is missing: {exc}")
		return metadata

	def load_doctype(self, doctype_folder):
		path = (
			APP_ROOT
			/ "dinext_common"
			/ "doctype"
			/ doctype_folder
			/ f"{doctype_folder}.json"
		)
		return json.loads(path.read_text())

	def test_generic_approval_widgets_are_shipped_as_standard_records(self):
		from dinext_common import hooks

		module = APP_ROOT / "dinext_common"
		workspace = json.loads((module / "workspace/my_approvals/my_approvals.json").read_text())
		cards = {
			card["name"]: card
			for path in (module / "number_card").glob("*/*.json")
			for card in (json.loads(path.read_text()),)
		}
		for row in workspace["number_cards"]:
			with self.subTest(card=row["number_card_name"]):
				card = cards[row["number_card_name"]]
				self.assertEqual(card["document_type"], "Workflow Task")
				self.assertEqual(card["type"], "Custom")
				self.assertEqual(
					{field["fieldname"] for field in json.loads(card["filters_config"])},
					{"workflow", "reference_doctype"},
				)

		charts = {
			chart["name"]: chart
			for path in (module / "dashboard_chart").glob("*/*.json")
			for chart in (json.loads(path.read_text()),)
		}
		sources = {
			json.loads(path.read_text())["name"]
			for path in (module / "dashboard_chart_source").glob("*/*.json")
		}
		reports = {row["link_to"] for row in workspace["shortcuts"]}
		for row in workspace["charts"]:
			with self.subTest(chart=row["chart_name"]):
				chart = charts[row["chart_name"]]
				self.assertEqual(chart["chart_type"], "Custom")
				self.assertFalse(chart.get("currency"))
				self.assertIn(chart["source"], sources)
				self.assertIn(chart["source"], reports)
				options = json.loads(chart["custom_options"])
				self.assertIs(options["animate"], False)
				self.assertIs(options["disableEntryAnimation"], True)
		fixture_doctypes = {entry["doctype"] for entry in hooks.fixtures if isinstance(entry, dict)}
		self.assertNotIn("Dashboard Chart", fixture_doctypes)

	def test_upgrades_a_retargeted_chart_with_blank_legacy_filters(self):
		metadata = self.metadata()
		module = APP_ROOT / "dinext_common"
		definition = json.loads(
			(module / "dashboard_chart/pending_approvals_by_document_type/pending_approvals_by_document_type.json").read_text()
		)
		chart = metadata.frappe._dict(
			name=definition["name"], module=definition["module"], is_standard=1,
			chart_type="Report", report_name="Approval Load", filters_json="", roles=[{}],
		)
		report = metadata.frappe._dict(
			name="Approval Load", ref_doctype="Workflow Task", report_type="Script Report",
			filters=[metadata.frappe._dict(fieldname="include_optional_transitions", fieldtype="Check")],
		)
		db = Mock()
		db.get_value.return_value = definition["module"]
		with (
			patch.object(metadata.frappe, "db", db),
			patch.object(metadata.frappe, "get_doc", side_effect=[chart, report]),
			patch.object(metadata.frappe, "clear_document_cache"),
		):
			metadata._upgrade_approval_chart(definition)

		self.assertEqual(db.set_value.call_args.args[2]["source"], "Approval Load")
		self.assertEqual(json.loads(db.set_value.call_args.args[2]["filters_json"]), {})

	def test_chart_upgrade_keeps_native_axes_custom_report_and_explicit_empty_filters(self):
		metadata = self.metadata()
		path = APP_ROOT / "dinext_common/dashboard_chart/open_rounds_by_document_type"
		definition = json.loads((path / "open_rounds_by_document_type.json").read_text())
		canonical = metadata.frappe._dict(
			name=definition["source"], ref_doctype="Workflow Task", report_type="Script Report",
			filters=[metadata.frappe._dict(fieldname="include_optional_transitions", fieldtype="Check")],
		)
		custom = metadata.frappe._dict(
			name="Regional round overview", report_type="Custom Report", reference_report=canonical.name,
		)
		for name, report, chart_settings in [
			("native axes", canonical, {"x_field": "group_label", "y_axis": [{"y_field": "open_rounds"}]}),
			("custom report", custom, {"use_report_chart": 1}),
			("explicit empty", canonical, {"use_report_chart": 1}),
		]:
			with self.subTest(name=name):
				chart = metadata.frappe._dict(
					name=definition["name"], module=definition["module"], is_standard=1,
					chart_type="Report", report_name=report.name, filters_json="{}", roles=[{}],
					**chart_settings,
				)
				records = [chart, report] if report is canonical else [chart, report, canonical]
				db = Mock()
				db.get_value.return_value = definition["module"]
				with (
					patch.object(metadata.frappe, "db", db),
					patch.object(metadata.frappe, "get_doc", side_effect=records),
					patch.object(metadata.frappe, "clear_document_cache"),
				):
					metadata._upgrade_approval_chart(definition)

				updates = db.set_value.call_args.args[2]
				self.assertEqual(updates["chart_type"], "Custom")
				self.assertEqual(updates["source"], canonical.name)
				self.assertEqual(updates["report_name"], custom.name if report is custom else None)
				self.assertEqual(json.loads(updates["filters_json"]), {})
				self.assertTrue({"x_field", "y_axis", "use_report_chart"}.isdisjoint(updates))

	def test_adds_missing_chart_options_without_replacing_existing_settings(self):
		metadata = self.metadata()
		path = APP_ROOT / "dinext_common/dashboard_chart/approval_deadline_discipline_trend"
		definition = json.loads((path / "approval_deadline_discipline_trend.json").read_text())
		chart = metadata.frappe._dict({
			**definition,
			"source": "Approval Duration",
			"filters_json": '{"workflow": "Selected flow"}',
			"custom_options": '{"animate": true, "lineOptions": {"showDots": false}}',
		})
		db = Mock()
		db.get_value.return_value = definition["module"]
		db.set_value.side_effect = lambda _doctype, _name, values, **_kwargs: chart.update(values)
		with (
			patch.object(metadata.frappe, "db", db),
			patch.object(metadata.frappe, "get_doc", return_value=chart),
			patch.object(metadata.frappe, "clear_document_cache"),
		):
			metadata._upgrade_approval_chart(definition)
			metadata._upgrade_approval_chart(definition)

		self.assertEqual(
			json.loads(chart.custom_options),
			{"animate": True, "disableEntryAnimation": True, "lineOptions": {"showDots": False}},
		)
		self.assertEqual(chart.source, "Approval Duration")
		self.assertEqual(chart.filters_json, '{"workflow": "Selected flow"}')
		self.assertEqual(set(db.set_value.call_args.args[2]), {"custom_options"})
		db.set_value.assert_called_once()

	def test_repairs_existing_standard_card_without_replacing_its_configuration(self):
		metadata = self.metadata()
		definition = json.loads(
			(APP_ROOT / "dinext_common/number_card/открытые_раунды/открытые_раунды.json").read_text()
		)
		card = metadata.frappe._dict(
			{**definition, "document_type": "User Timesheet Position", "label": "Administrator's label",
			 "filters_json": '{"workflow": "Selected flow"}'}
		)
		db = Mock()
		db.set_value.side_effect = lambda _doctype, _name, values, **_kwargs: card.update(values)
		with (
			patch.object(metadata.frappe, "db", db),
			patch.object(metadata.frappe, "get_doc", return_value=card),
			patch.object(metadata.frappe, "clear_document_cache"),
		):
			metadata._upgrade_approval_card(definition)
			metadata._upgrade_approval_card(definition)

		self.assertEqual(card.label, "Administrator's label")
		self.assertEqual(card.filters_json, '{"workflow": "Selected flow"}')
		db.set_value.assert_called_once_with(
			"Number Card", card.name, {"document_type": "Workflow Task"}, update_modified=False
		)

	def test_does_not_modify_card_with_known_name_but_different_ownership(self):
		metadata = self.metadata()
		definition = json.loads(
			(APP_ROOT / "dinext_common/number_card/открытые_раунды/открытые_раунды.json").read_text()
		)
		for overrides in ({"module": "Another App"}, {"is_standard": 0}, {"method": "another.method"}):
			with self.subTest(overrides=overrides):
				card = metadata.frappe._dict({**definition, "is_public": 1, **overrides})
				with (
					patch.object(metadata.frappe, "db", Mock()) as db,
					patch.object(metadata.frappe, "get_doc", return_value=card),
				):
					metadata._upgrade_approval_card(definition)

				self.assertEqual(card.is_public, 1)
				db.set_value.assert_not_called()

	def test_workflow_task_is_app_owned_with_audit_fields_and_safe_permissions(self):
		document = self.load_doctype("workflow_task")
		fields = {field["fieldname"]: field for field in document["fields"]}

		self.assertFalse(document.get("custom"))
		for fieldname in (
			"reference_doctype",
			"reference_name",
			"source_created_at",
			"source_title",
			"source_owner",
			"workflow",
			"workflow_state",
			"approval_round_id",
			"round_status",
			"round_manifest",
			"transition_uuid",
			"transition_semantic_hash",
			"approver",
			"policy",
			"threshold",
			"entry_fingerprint",
			"entry_fingerprint_version",
			"content_fingerprint",
			"content_fingerprint_version",
			"vote_comment",
			"completed_at",
			"completion_source",
			"reused_from_workflow_task",
			"cancelled_at",
			"cancellation_reason",
			"source_deleted_at",
			"finalization_status",
			"submission_queue",
			"failure_metadata",
			"correlation_id",
		):
			self.assertIn(fieldname, fields)

		self.assertEqual(fields["reference_name"]["options"], "reference_doctype")
		self.assertEqual(
			fields["round_status"]["options"],
			"Open\nStalled\nFinalizing\nTransitioned\nCancelled\nConflicted",
		)
		self.assertEqual(
			fields["completion_source"]["depends_on"],
			"eval:doc.status=='Completed'",
		)
		self.assertEqual(
			fields["reused_from_workflow_task"]["depends_on"],
			"eval:doc.reused_from_workflow_task",
		)
		self.assertEqual(
			fields["cancellation_reason"]["depends_on"],
			"eval:doc.status=='Cancelled'",
		)
		all_permission = next(row for row in document["permissions"] if row["role"] == "All")
		self.assertEqual(all_permission["read"], 1)
		self.assertEqual(all_permission["report"], 1)
		self.assertEqual(all_permission["select"], 1)
		self.assertFalse(all_permission.get("write", 0))
		self.assertFalse(all_permission.get("create", 0))
		self.assertFalse(all_permission.get("delete", 0))

	def test_available_transition_snapshot_is_app_owned_and_read_only(self):
		document = self.load_doctype("available_workflow_transitions")
		fields = {field["fieldname"]: field for field in document["fields"]}

		self.assertFalse(document.get("custom"))
		for fieldname in (
			"transition_uuid",
			"transition_semantic_hash",
			"transition_idx",
			"allowed_role",
			"policy",
			"threshold",
			"comment_is_required",
			"auto_complete_unchanged",
			"eligible_approvers",
		):
			self.assertIn(fieldname, fields)
			self.assertEqual(fields[fieldname].get("read_only"), 1)
		self.assertEqual(fields["threshold"]["depends_on"], "eval:doc.policy=='Minimum'")

	def test_core_custom_fields_have_conditional_visibility(self):
		metadata = self.metadata()
		by_doctype = metadata.get_workflow_approval_custom_fields()
		transition = {field["fieldname"]: field for field in by_doctype["Workflow Transition"]}
		workflow = {field["fieldname"]: field for field in by_doctype["Workflow"]}
		action = {field["fieldname"]: field for field in by_doctype["Workflow Action"]}

		action_master = {
			field["fieldname"]: field for field in by_doctype["Workflow Action Master"]
		}
		icon = action_master["custom_icon"]
		self.assertEqual(icon["fieldtype"], "Data")
		self.assertEqual(icon["label"], "Icon")
		self.assertEqual(icon["insert_after"], "workflow_action_name")
		self.assertNotIn("reqd", icon)
		self.assertEqual(
			transition["custom_minimum_approvals"]["depends_on"],
			"eval:doc.custom_parallel_approval_policy=='Minimum'",
		)
		self.assertEqual(
			transition["custom_minimum_approvals"]["mandatory_depends_on"],
			"eval:doc.custom_parallel_approval_policy=='Minimum'",
		)
		self.assertEqual(workflow["custom_group_send_times"]["depends_on"], metadata.DAILY_SEND_TIME_CONDITION)
		self.assertEqual(
			workflow["custom_group_send_times"]["mandatory_depends_on"],
			metadata.DAILY_SEND_TIME_CONDITION,
		)
		self.assertEqual(
			workflow["custom_attach_document_pdf"]["depends_on"],
			metadata.IMMEDIATE_EMAIL_CONDITION,
		)
		for fieldname in (
			"custom_workflow_task",
			"custom_approval_round_id",
			"custom_notification_mode",
			"custom_notification_status",
			"custom_last_digest_slot",
			"custom_delivery_key",
		):
			self.assertIn(fieldname, action)
			self.assertEqual(action[fieldname].get("read_only"), 1)

	def test_workflow_validation_normalizes_policy_and_rejects_duplicates(self):
		metadata = self.metadata()
		first = SimpleNamespace(
			state="Pending",
			action="Approve",
			next_state="Approved",
			allowed="Manager",
			custom_transition_uuid="transition-1",
			custom_parallel_approval_policy="",
			custom_minimum_approvals=None,
		)
		workflow = SimpleNamespace(
			transitions=[first],
			send_email_alert=0,
			custom_group_workflow_action_emails=0,
			custom_approval_monitor_roles=[],
		)

		metadata.validate_workflow_configuration(workflow)
		self.assertEqual(first.custom_parallel_approval_policy, "Any")

		duplicate = SimpleNamespace(**vars(first))
		duplicate.custom_transition_uuid = "transition-2"
		duplicate.allowed = "Other"
		workflow.transitions.append(duplicate)
		metadata.validate_workflow_configuration(workflow)
		self.assertEqual(len(workflow.transitions), 2)

		duplicate.custom_transition_uuid = first.custom_transition_uuid
		with self.assertRaises(ValueError):
			metadata.validate_workflow_configuration(workflow)

	def test_empty_policy_with_all_users_flag_becomes_all_and_uuid_is_stable(self):
		metadata = self.metadata()
		transition = SimpleNamespace(
			state="Pending",
			action="Approve",
			next_state="Approved",
			allowed="Manager",
			custom_transition_uuid="",
			custom_parallel_approval_policy="",
			custom_all_users_with_role=1,
			custom_minimum_approvals=None,
		)
		workflow = SimpleNamespace(
			transitions=[transition],
			send_email_alert=0,
			custom_group_workflow_action_emails=0,
			custom_approval_monitor_roles=[],
		)

		metadata.validate_workflow_configuration(workflow)
		self.assertEqual(transition.custom_parallel_approval_policy, "All")
		assigned = transition.custom_transition_uuid
		self.assertTrue(assigned)
		metadata.validate_workflow_configuration(workflow)
		self.assertEqual(transition.custom_transition_uuid, assigned)

	def test_timesheet_fixtures_and_desk_hooks_keep_transition_identity(self):
		from dinext_common import hooks

		timesheets_root = app_package("dinext_timesheets")
		fixture = timesheets_root / "setup" / "defaults" / "workflow.json"
		workflows = json.loads(fixture.read_text())
		for workflow in workflows:
			for transition in workflow["transitions"]:
				self.assertTrue(transition["custom_transition_uuid"])
				self.assertIn(transition["custom_parallel_approval_policy"], {"Any", "All", "Minimum"})
				if transition["action"] == "Approve":
					self.assertEqual(transition["custom_parallel_approval_policy"], "All")
		patch = (
			APP_ROOT / "patches" / "v1_0" / "generalize_parallel_workflow_approvals.py"
		).read_text()
		self.assertNotIn("generate_hash", patch)
		self.assertIn(
			"dinext_common.workflow_approval.metadata.ensure_transition_identity",
			hooks.after_migrate,
		)
		self.assertIn(
			"dinext_common.workflow_approval.metadata.ensure_workflow_approval_desk_records",
			hooks.after_migrate,
		)
		metadata_source = (APP_ROOT / "workflow_approval" / "metadata.py").read_text()
		workspace = json.loads(
			(APP_ROOT / "dinext_common" / "workspace" / "my_approvals" / "my_approvals.json").read_text()
		)
		cards = {row["number_card_name"] for row in workspace["number_cards"]}
		self.assertIn("My open approvals", cards)
		self.assertIn("Открытые раунды", cards)
		self.assertIn("Pending approvals by document type", {row["chart_name"] for row in workspace["charts"]})
		self.assertIn("chart", {row["type"] for row in json.loads(workspace["content"])})
		shortcuts = {row["link_to"] for row in workspace["shortcuts"]}
		self.assertIn("My Approvals", shortcuts)
		self.assertIn("Approval Load", shortcuts)
		self.assertNotIn("custom_block_name", metadata_source)
		self.assertNotIn("my_approvals_workspace.js", metadata_source)
		self.assertNotIn('"Требуют решения"', metadata_source)
		form_script = (timesheets_root / "public" / "js" / "user_timesheet" / "data.js").read_text()
		if "get_timesheet_context" in form_script:
			context_api = (
				timesheets_root / "dinext_timesheets" / "user_timesheet" / "api.py"
			).read_text().split("def get_timesheet_context(", 1)[1].split("@frappe.whitelist()", 1)[0]
			self.assertIn('parent.check_permission("read")', context_api)
		else:
			# The current Timesheets form uses the standard permission-filtered list API.
			self.assertIn("frappe.desk.reportview.get_list", form_script)
			adapter = (APP_ROOT / "public" / "js" / "workflow_scenarios.js").read_text()
			self.assertIn("patchTimesheetData", adapter)
			self.assertIn("get_workflow_contexts", adapter)

		banner = (APP_ROOT / "public" / "js" / "workflow_approval.js").read_text()
		paint = banner.split("const paintApprovalBanner =", 1)[1].split("const scheduleBanner =", 1)[0]
		self.assertIn("get_form_approval_banner", paint)
		self.assertNotIn(".catch(() => [])", paint)
		project_perm = json.loads(
			(
				app_package("dinext_projects") / "fixtures" / "custom_docperm.json"
			).read_text()
		)
		approver_project = [
			row
			for row in project_perm
			if row.get("parent") == "Project" and row.get("role") == "Dinext_UTP_Appoval"
		]
		self.assertEqual(len(approver_project), 1)
		self.assertEqual(approver_project[0]["read"], 1)
		self.assertEqual(approver_project[0]["write"], 0)
		# Any Custom DocPerm on a widget DocType replaces its standard Desk User read for everyone.
		widget_perms = [
			row for row in project_perm if row.get("parent") in ("Number Card", "Custom HTML Block")
		]
		self.assertEqual(widget_perms, [])
		self.assertNotIn('"doctype": "Custom DocPerm"', metadata_source)

	def test_workflow_action_menus_use_one_icon_helper(self):
		banner = (APP_ROOT / "public" / "js" / "workflow_approval.js").read_text()
		self.assertIn("frappe.dinext.workflowActionLabel = workflowActionLabel", banner)
		self.assertIn("document.getElementById", banner)
		self.assertIn("return workflowTransitionLabel(transition, text);", banner)
		self.assertIn("add_action_item(transitionLabel(action, transitions)", banner)
		self.assertIn("add_actions_menu_item(transitionLabel(transition, transitions)", banner)
		self.assertIn('__("Comment required for {0}", [__(transition.action)])', banner)
		timesheet = (
			app_package("dinext_timesheets") / "public" / "js" / "user_timesheet" / "workflow.js"
		).read_text()
		self.assertRegex(timesheet, r"frappe\.dinext\?\.workflowTransitionLabel\?\.\(\s*transition(?:,|\))")
		self.assertIn("frm._ut_wf_button_labels.push(label)", timesheet)
		icons = {
			"Submit for Approval": "arrow-up-right",
			"Approve": "check",
			"Reject": "close",
			"Stop Workflow": "reply",
			"Edit": "edit",
		}
		for app in ("dinext_common", "dinext_timesheets", "dinext_projects", "dinext_projects_pl"):
			rows = json.loads(
				(
					app_package(app) / "fixtures" / "workflow_action_master.json"
				).read_text()
			)
			filled = {
				row["name"]: row.get("custom_icon")
				for row in rows
				if row.get("custom_icon")
			}
			if app == "dinext_common":
				self.assertEqual(filled, icons)
			else:
				self.assertFalse(set(icons).intersection(row["name"] for row in rows))

	def test_application_can_register_its_own_approver_banner(self):
		banner = (APP_ROOT / "public" / "js" / "workflow_approval.js").read_text()
		self.assertIn("frappe.boot.dinext_workflow_custom_form_banners?.includes(doctype)", banner)
		self.assertNotIn('"User Timesheet"', banner)
		self.assertNotIn('"Application For Leave"', banner)
		self.assertIn("frappe.dinext.paintRebuildRounds", banner)
		self.assertIn("banner.rounds", banner)

	def test_workflow_validation_requires_minimum_and_daily_schedule(self):
		metadata = self.metadata()
		transition = SimpleNamespace(
			state="Pending",
			action="Approve",
			next_state="Approved",
			allowed="Manager",
			custom_transition_uuid="transition-1",
			custom_parallel_approval_policy="Minimum",
			custom_minimum_approvals=0,
		)
		workflow = SimpleNamespace(
			transitions=[transition],
			send_email_alert=1,
			custom_group_workflow_action_emails=1,
			custom_group_interval_unit="Days",
			custom_group_interval_value=1,
			custom_group_send_time=None,
			custom_approval_monitor_roles=[],
		)

		with self.assertRaises(ValueError):
			metadata.validate_workflow_configuration(workflow)

		transition.custom_minimum_approvals = 1
		with self.assertRaises(ValueError):
			metadata.validate_workflow_configuration(workflow)

	def test_hooks_register_parent_validation_and_source_delete_audit(self):
		from dinext_common import hooks

		self.assertIn(
			"dinext_common.workflow_approval.metadata.validate_workflow_doc",
			hooks.doc_events["Workflow"]["validate"],
		)
		self.assertIn(
			"dinext_common.workflow_approval.lifecycle.on_source_trash",
			hooks.doc_events["*"]["on_trash"],
		)
		self.assertIn("Workflow Task", hooks.ignore_links_on_delete)

	def test_model_migration_patch_is_registered_post_sync(self):
		patches = (APP_ROOT / "patches.txt").read_text()

		self.assertIn(
			"dinext_common.patches.v1_0.generalize_parallel_workflow_approvals",
			patches,
		)
