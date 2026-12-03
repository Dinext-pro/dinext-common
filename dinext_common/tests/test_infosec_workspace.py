"""Permission and migration contracts for the Information Security workspace."""

import csv
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common import workspace_hub
from dinext_common.infosec import workspace
from dinext_common.setup.workspace import filter_workspace_navigation


class LocalContextTestCase(TestCase):
	def patch_local(self, field, value):
		if hasattr(frappe.local, field):
			self.addCleanup(setattr, frappe.local, field, getattr(frappe.local, field))
		else:
			self.addCleanup(delattr, frappe.local, field)
		setattr(frappe.local, field, value)


class TestInformationSecurityWorkspace(LocalContextTestCase):
	def setUp(self):
		self.patch_local("flags", frappe._dict(in_test=True))
		self.patch_local("audit_report_read_invoked", False)

	def test_all_standard_cards_have_localized_descriptions(self):
		translations = Path(__file__).resolve().parents[1] / "translations" / "ru.csv"
		with translations.open(encoding="utf-8", newline="") as stream:
			rows = list(csv.reader(stream))

		for _, _, target, _, description, _, _ in workspace.CARDS:
			with self.subTest(target=target):
				self.assertTrue(description.strip())
				matches = [row[1] for row in rows if len(row) > 1 and row[0] == description]
				self.assertEqual(len(matches), 1)
				self.assertRegex(matches[0], r"[А-Яа-яЁё]")

	def test_navigation_requires_current_workspace_access(self):
		pages = [{"name": "Dinext"}, {"name": workspace.WORKSPACE}]
		database = SimpleNamespace(exists=lambda doctype, name: name)
		with (
			patch.object(frappe, "db", database),
			patch.object(frappe, "throw", side_effect=frappe.PermissionError),
			patch.object(workspace, "_", str),
			patch.object(workspace_hub, "_", str),
			patch.object(workspace, "can_open_workspace", return_value=False),
		):
			self.assertEqual(filter_workspace_navigation(pages), pages[:1])
			with self.assertRaises(frappe.PermissionError):
				workspace.get_desktop_page(json.dumps(pages[1]))
			with self.assertRaises(frappe.PermissionError):
				workspace_hub.get_workspace_hub(workspace.WORKSPACE)

	def test_form_metadata_ignores_only_optional_kanban_messages(self):
		from frappe.desk.form import load

		log = [{"message": "Prior message"}]
		self.patch_local("message_log", log)
		self.patch_local("session", SimpleNamespace(user="reader@example.invalid"))

		def original(*args):
			log.extend([{"message": "No permission to read Kanban Board"}, {"message": "Other warning"}])
			return "use_cache"

		with patch.object(workspace, "_", str), patch.object(load, "getdoctype", side_effect=original):
			self.assertEqual(workspace.get_doctype_meta("Dinext Workspace Settings"), "use_cache")
		self.assertEqual(log, [{"message": "Prior message"}, {"message": "Other warning"}])

	def test_other_form_metadata_reaches_the_installed_override(self):
		from frappe.desk.form import load

		def app_override(**kwargs):
			return workspace.get_doctype_meta(**kwargs) + " managed metadata"

		with (
			patch.object(frappe, "get_hooks", return_value={"frappe.desk.form.load.getdoctype": [
				"client.module.getdoctype", f"{workspace.__name__}.get_doctype_meta",
			]}),
			patch.object(frappe, "get_attr", return_value=app_override),
			patch.object(load, "getdoctype", return_value="native"),
		):
			self.assertEqual(workspace.get_doctype_meta("Document"), "native managed metadata")

	def test_standard_security_cards_enforce_purpose_even_without_configured_role(self):
		with (
			patch.object(workspace, "can", side_effect=lambda action: action == "application"),
			patch.object(workspace, "_can_run_report", return_value=True) as check_report,
		):
			self.assertTrue(workspace.can_view_hub_item("Report", "Application Audit Journal"))
			for element_type, target in (
				("Report", "Administrative Audit Journal"),
				("Page", "audit-export"),
				("Page", "audit-rotation"),
				("Page", "audit-snapshots"),
				("DocType", "Information Security Settings"),
			):
				with self.subTest(target=target):
					self.assertFalse(workspace.can_view_hub_item(element_type, target))
			check_report.assert_called_once_with("Application Audit Journal")

	def test_operation_pages_require_current_grant(self):
		database = SimpleNamespace(exists=lambda doctype, name: name.casefold())
		with (
			patch.object(frappe, "db", database),
			patch.object(frappe, "throw", side_effect=frappe.PermissionError),
			patch.object(workspace, "_", str),
			patch.object(workspace, "can", return_value=False) as can,
		):
			with self.assertRaises(frappe.PermissionError):
				workspace.get_operations_page("AUDIT-ROTATION")
			can.assert_called_once_with("rotation")

	def test_report_requeries_the_current_scope_and_passes_the_cursor(self):
		from dinext_common.dinext_common.report.application_audit_journal.application_audit_journal import execute

		row = {"event_id": "audit-test", "generation": "closed-generation", "details": {"action": "view"}}
		filters = {"generation": "closed-generation", "cursor": "current"}
		with (
			patch.object(workspace, "can", return_value=False),
			patch.object(workspace, "_", str),
			patch.object(workspace, "read_audit_events", return_value={"rows": [row], "next_cursor": "next"}) as read,
		):
			columns, rows, status = execute(filters)
		read.assert_called_once_with("application", {"generation": "closed-generation"}, "current")
		self.assertEqual(filters, {"generation": "closed-generation", "cursor": "current"})
		self.assertIn("event_id", {column["fieldname"] for column in columns})
		self.assertEqual(rows, [dict(row, details='{"action":"view"}')])
		self.assertIn("generation=closed-generation", status)
		self.assertIn("cursor=next", status)

	def test_journals_offer_context_only_for_enriched_events(self):
		context = {
			"subject_id": "00000000-0000-4000-8000-000000000001",
			"target_id": "00000000-0000-4000-8000-000000000002",
			"trace_id": "0123456789abcdef0123456789abcdef",
			"gateway_request_id": "synthetic-gateway-request",
		}
		enriched = {"event_id": "current", "details": {}, "context": context}
		legacy = {"event_id": "legacy", "details": {}}
		for stream in workspace.REPORTS:
			with (
				self.subTest(stream=stream),
				patch.object(workspace, "can", return_value=False),
				patch.object(workspace, "_", str),
				patch.object(workspace, "read_audit_events", return_value={"rows": [enriched, legacy], "next_cursor": None}) as read,
			):
				columns, rows, _ = workspace.execute_journal(stream)
				self.assertIn("has_investigation_context", {column["fieldname"] for column in columns})
				self.assertIs(rows[0]["has_investigation_context"], True)
				self.assertNotIn("context", rows[0])
				self.assertNotIn("has_investigation_context", rows[1])
				read.assert_called_once_with(stream, {}, None)


class TestInformationSecurityCatalogMigration(FrappeTestCase):
	def test_upgrade_refreshes_only_previous_default_descriptions(self):
		from dinext_common.patches.v1_0 import refresh_information_security_card_descriptions

		name = "Security Card Copy Acceptance"
		previous_rows = (
			(
				"Report", "Application Audit Journal",
				"Investigate application activity and access decisions.", "dinext_common",
			),
			("DocType", "User", None, "dinext_common"),
			("DocType", "User Permission", "", "dinext_common"),
			("DocType", "Role", "Site role guidance", "dinext_common"),
			("DocType", "Role Profile", "", "custom_app"),
			("Report", "Administrative Audit Journal", "", "dinext_common"),
			("DocType", "Note", "Site card", "dinext_common"),
		)
		catalog = frappe.get_doc({
			"doctype": "Dinext Workspace Settings",
			"settings_name": name,
			"items": [
				{
					"section": "Site records",
					"element_type": element,
					"target": target,
					"label": f"Site label for {target}",
					"description": description,
					"enabled": 0,
					"source_app": source,
				}
				for element, target, description, source in previous_rows
			],
		}).insert(ignore_permissions=True)
		defaults = {
			(element, target): description for _, element, target, _, description, _, _ in workspace.CARDS
		}
		before = [(row.name, row.label, row.enabled, row.description) for row in catalog.reload().items]

		with patch.object(workspace, "WORKSPACE", name):
			for _ in range(2):
				refresh_information_security_card_descriptions.execute()
				after = [(row.name, row.label, row.enabled, row.description) for row in catalog.reload().items]
				self.assertEqual([row[:3] for row in after], [row[:3] for row in before])
				self.assertEqual([row[3] for row in after[:3]], [
					defaults[element, target] for element, target, _, _ in previous_rows[:3]
				])
				self.assertEqual(after[3:], before[3:])

	def test_provision_missing_workspace_without_replacing_existing_layout(self):
		name = "Security Workspace Acceptance"
		with patch.object(workspace, "WORKSPACE", name):
			self.assertFalse(frappe.db.exists("Workspace", name))
			workspace._ensure_workspace_document()
			page = frappe.get_doc("Workspace", name)
			self.assertEqual({row.role for row in page.roles}, set(workspace.WORKSPACE_ROLES))
			self.assertEqual(page.custom_blocks[0].custom_block_name, workspace.HUB_BLOCK)
			self.assertEqual(page.icon, "es-line-lock")
			frappe.db.set_value("Workspace", name, "content", "[]")
			workspace._ensure_workspace_document()
			self.assertEqual(frappe.db.get_value("Workspace", name, "content"), "[]")

	def test_upgrade_refreshes_only_previous_default_icons(self):
		from dinext_common.patches.v1_0 import use_theme_aware_information_security_icons

		name = "Security Icon Acceptance"
		with patch.object(workspace, "WORKSPACE", name):
			workspace._ensure_workspace_document()
			frappe.db.set_value("Workspace", name, "icon", "lock")
			catalog = frappe.get_doc({
				"doctype": "Dinext Workspace Settings",
				"settings_name": name,
				"items": [
					{
						"section": "Storage and Delivery",
						"element_type": "Page",
						"target": target,
						"label": target,
						"icon": icon,
						"source_app": "dinext_common",
					}
					for target, icon in (("audit-export", "download"), ("audit-rotation", "file"))
				],
			}).insert(ignore_permissions=True)

			use_theme_aware_information_security_icons.execute()
			self.assertEqual(frappe.db.get_value("Workspace", name, "icon"), "es-line-lock")
			self.assertEqual([row.icon for row in catalog.reload().items], ["es-line-download", "file"])

			frappe.db.set_value("Workspace", name, "icon", "share")
			use_theme_aware_information_security_icons.execute()
			self.assertEqual(frappe.db.get_value("Workspace", name, "icon"), "share")
			self.assertEqual([row.icon for row in catalog.reload().items], ["es-line-download", "file"])

	def test_role_upgrade_preserves_narrow_assignments_and_custom_card_restrictions(self):
		from dinext_common.infosec import settings
		from dinext_common.patches.v1_0 import consolidate_information_security_roles

		name = "Security Role Acceptance"
		legacy = {action: f"{name} {action}" for action in settings.LEGACY_ACTION_ROLES}
		for role in legacy.values():
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
		profile = frappe.get_doc({
			"doctype": "Role Profile",
			"role_profile": name,
			"roles": [{"role": legacy["application"]}],
		}).insert(ignore_permissions=True)
		reports = {"application": f"{name} Application", "administrative": f"{name} Administrative"}
		catalog = frappe.get_doc({
			"doctype": "Dinext Workspace Settings",
			"settings_name": name,
			"roles": [{"role": role} for role in (*legacy.values(), "System Manager")],
			"items": [
				{
					"section": "Audit Journals", "element_type": "Report", "target": target, "label": target,
					"source_app": "dinext_common", "required_role": role,
				}
				for target, role in (
					(reports["application"], legacy["application"]),
					(reports["administrative"], "Workspace Manager"),
				)
			],
		}).insert(ignore_permissions=True)
		with (
			patch.object(workspace, "WORKSPACE", name),
			patch.object(workspace, "REPORTS", reports),
			patch.object(settings, "LEGACY_ACTION_ROLES", legacy),
		):
			for _ in range(2):
				consolidate_information_security_roles.execute()
				self.assertEqual(
					{row.role for row in catalog.reload().roles},
					{legacy["application"], settings.AUDITOR_ROLE, "System Manager"},
				)
				self.assertEqual([row.required_role for row in catalog.items], [None, "Workspace Manager"])
				self.assertEqual([row.role for row in profile.reload().roles], [legacy["application"]])
				self.assertTrue(frappe.db.exists("Role", legacy["application"]))
				self.assertFalse(frappe.db.exists("Role", legacy["administrative"]))

	def test_raw_storage_and_prepared_results_deny_native_access(self):
		from dinext_common.infosec import journal

		state = frappe.get_doc(journal.STATE, "application")
		self.assertFalse(state.has_permission("read", user="Guest"))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_list(journal.STATE, pluck="name", user="Guest")
		cached = frappe.get_doc({
			"doctype": "Prepared Report", "report_name": "Application Audit Journal", "status": "Completed",
		})
		self.assertFalse(cached.has_permission("read", user="Guest"))

	def test_default_catalog_registration_preserves_site_customizations(self):
		workspace.ensure_workspace()
		catalog = frappe.get_doc("Dinext Workspace Settings", workspace.WORKSPACE)
		card = next(row for row in catalog.items if row.target == "Application Audit Journal")
		card.enabled = 0
		card.label = "Site audit report"
		card.section = "Site records"
		card.required_role = "Workspace Manager"
		catalog.save(ignore_permissions=True)
		for _ in range(2):
			workspace.ensure_workspace()
		catalog.reload()
		cards = [row for row in catalog.items if row.target == "Application Audit Journal"]
		self.assertEqual(len(cards), 1)
		self.assertEqual(
			(cards[0].enabled, cards[0].label, cards[0].section, cards[0].required_role),
			(0, "Site audit report", "Site records", "Workspace Manager"),
		)


class TestAuditReportDelivery(LocalContextTestCase):
	def setUp(self):
		for field, value in (
			("flags", frappe._dict(in_test=True)),
			("session", SimpleNamespace(user="test-reader@example.invalid")),
			("form_dict", {"report_name": "Audit Report Alias"}),
			("audit_private_response", False),
			("audit_report_read_invoked", False),
		):
			self.patch_local(field, value)

	@staticmethod
	def _report_value(doctype, filters, fields, as_dict=False):
		if filters["name"] == "Application Audit Journal":
			return SimpleNamespace(name=filters["name"], ref_doctype="Dinext Workspace Settings", reference_report=None)
		if filters["name"] == "Audit Report Alias":
			return SimpleNamespace(name=filters["name"], ref_doctype="Note", reference_report="Application Audit Journal")

	def test_native_run_uses_session_user_and_never_prepared_data(self):
		from dinext_common.infosec import report_access

		database = SimpleNamespace(get_value=self._report_value)
		with (
			patch.object(frappe, "db", database),
			patch.object(report_access, "authorize") as authorize,
			patch.object(report_access.query_report, "run", return_value={"result": []}) as original,
		):
			result = report_access.run("Application Audit Journal", user="another@example.invalid")
		self.assertEqual(result, {"result": []})
		authorize.assert_called_once_with("application", target_type="Report", target_name="Application Audit Journal")
		self.assertEqual(original.call_args.args[2:4], ("test-reader@example.invalid", True))

	def test_native_alias_and_export_are_denied_before_result(self):
		from dinext_common.infosec import report_access

		database = SimpleNamespace(get_value=self._report_value)
		with (
			patch.object(frappe, "db", database),
			patch.object(report_access, "_reject_delivery", side_effect=frappe.PermissionError) as reject,
			patch.object(report_access.query_report, "run") as original,
			patch.object(report_access.query_report, "export_query") as export,
		):
			with self.assertRaises(frappe.PermissionError):
				report_access.run("Audit Report Alias")
			reject.assert_called_with("Audit Report Alias", "report")
			with self.assertRaises(frappe.PermissionError):
				report_access.export_query()
			reject.assert_called_with("Audit Report Alias", "export")
		original.assert_not_called()
		export.assert_not_called()

	def test_legacy_prepared_report_endpoint_is_checked_before_native_download(self):
		from dinext_common.infosec import report_access

		method = "frappe.core.doctype.prepared_report.prepared_report.download_attachment"
		self.patch_local("request", SimpleNamespace(path=f"/api/method/{method}", method="GET"))
		self.patch_local("form_dict", {"dn": "legacy-cached-journal"})
		self.patch_local("session", SimpleNamespace(user="Administrator"))
		database = SimpleNamespace(get_value=lambda *_: "Application Audit Journal")
		with (
			patch.object(frappe, "db", database),
			patch.object(report_access, "_protected_report", return_value=True),
			patch.object(report_access, "_reject_delivery", side_effect=frappe.PermissionError) as reject,
		):
			with self.assertRaises(frappe.PermissionError):
				report_access.guard_native_storage()
		reject.assert_called_once_with("Application Audit Journal", "prepared_report")

	def test_attachment_checks_preserve_native_permission_for_unrelated_files(self):
		from dinext_common.infosec import report_access
		from dinext_common.workflow_approval.report_access import WorkflowReportAttachment

		protected = report_access.AuditReportAttachment.__new__(report_access.AuditReportAttachment)
		protected.__dict__.update(attached_to_doctype="Prepared Report", attached_to_name="legacy-cached-journal")
		ordinary = report_access.AuditReportAttachment.__new__(report_access.AuditReportAttachment)
		ordinary.__dict__.update(attached_to_doctype="Note", attached_to_name="Synthetic")
		database = SimpleNamespace(get_value=lambda *_: "Application Audit Journal")
		with (
			patch.object(frappe, "db", database),
			patch.object(report_access, "_protected_report", return_value=True),
			patch.object(WorkflowReportAttachment, "is_downloadable", return_value=True) as original,
		):
			self.assertIsNone(report_access.has_report_attachment_permission(ordinary))
			self.assertFalse(protected.is_downloadable())
			self.assertTrue(ordinary.is_downloadable())
		original.assert_called_once()

	def test_report_form_metadata_has_its_own_gate_and_projection(self):
		from dinext_common.infosec import report_access

		metadata = {"doctype": "Report", "name": "Application Audit Journal", "ref_doctype": "Dinext Workspace Settings"}
		record = {**metadata, "query": "internal report details", "owner": "Administrator"}
		response = frappe._dict(docs=[])
		self.patch_local("response", response)
		database = SimpleNamespace(get_value=self._report_value)
		with (
			patch.object(frappe, "db", database),
			patch.object(report_access, "authorize") as authorize,
			patch.object(report_access.query_report, "get_report_doc", return_value=record) as original,
		):
			report_access.get_report_document("Report", "Application Audit Journal")
		authorize.assert_called_once_with("application", target_type="Report", target_name="Application Audit Journal")
		original.assert_called_once_with("Application Audit Journal")
		self.assertEqual(response.docs[0]["ref_doctype"], "Dinext Workspace Settings")
		self.assertNotIn("query", response.docs[0])
		self.assertNotIn("owner", response.docs[0])

	def test_authentication_guard_enforces_another_app_export_override(self):
		from dinext_common.infosec import report_access

		method = "example_app.reports.export_query"
		self.patch_local("request", SimpleNamespace(path=f"/api/v2/method/{method}", method="POST"))
		database = SimpleNamespace(get_value=self._report_value)
		with (
			patch.object(frappe, "db", database),
			patch.object(frappe, "get_hooks", return_value={"frappe.desk.query_report.export_query": [method]}),
			patch.object(report_access, "_reject_delivery", side_effect=frappe.PermissionError) as reject,
		):
			with self.assertRaises(frappe.PermissionError):
				report_access.guard_native_route()
		reject.assert_called_once_with("Audit Report Alias", "export")

	def test_supplied_chart_metadata_cannot_reuse_a_protected_cache(self):
		from dinext_common.infosec import report_access

		def get_value(doctype, filters, fields, as_dict=False):
			if doctype == "Dashboard Chart":
				return {"name": filters, "report_name": "Application Audit Journal"}
			return self._report_value(doctype, filters, fields, as_dict=as_dict)

		with (
			patch.object(frappe, "db", SimpleNamespace(get_value=get_value)),
			patch.object(report_access, "_reject_delivery", side_effect=frappe.PermissionError) as reject,
		):
			with self.assertRaises(frappe.PermissionError):
				report_access.get_dashboard_chart(chart={"name": "Cached audit chart"})
		reject.assert_called_once_with("Application Audit Journal", "aggregate")

	def test_fixture_reads_new_single_under_the_authorized_actor(self):
		from dinext_common.tests import infosec_workspace_ui as fixture

		owners = []

		def load_single():
			owners.append(frappe.session.user)
			return SimpleNamespace(save=lambda **kwargs: owners.append(frappe.session.user))

		original_user = frappe.session.user
		with (
			patch.object(frappe, "set_user", side_effect=lambda user: setattr(frappe.session, "user", user)),
			patch.object(fixture.settings, "get_settings", side_effect=load_single),
		):
			fixture._save_policy(lambda doc: None)
		self.assertEqual(owners, [fixture.USERS["policy"]] * 2)
		self.assertEqual(frappe.session.user, original_user)
