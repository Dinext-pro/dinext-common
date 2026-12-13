"""Permission and provisioning contracts for the Information Security workspace."""

import csv
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common import workspace_hub
from dinext_common.infosec import report_access, workspace
from dinext_common.setup.workspace import filter_workspace_navigation
from dinext_common.workspace_hub_access import HubTarget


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

	def test_configuration_fields_have_english_and_russian_help(self):
		app = Path(__file__).resolve().parents[1]
		with (app / "translations" / "ru.csv").open(encoding="utf-8", newline="") as stream:
			translations = list(csv.reader(stream))

		doctypes = [
			workspace.SETTINGS, "Personal Data Source", "Privacy Resource", "Privacy Consent Policy",
			"Privacy Consent Version",
		]
		for doctype in doctypes:
			slug = frappe.scrub(doctype)
			path = app / "dinext_common" / "doctype" / slug / f"{slug}.json"
			for field in json.loads(path.read_text(encoding="utf-8"))["fields"]:
				if field["fieldtype"] in {"Table", "Table MultiSelect"} and field["options"] not in doctypes:
					doctypes.append(field["options"])
				if field.get("read_only") or field.get("hidden") or field["fieldtype"] in {"Column Break", "Tab Break"}:
					continue
				with self.subTest(doctype=doctype, field=field["fieldname"]):
					description = field.get("description", "").strip()
					self.assertTrue(description, "The field needs a description and an example.")
					matches = [row[1] for row in translations if len(row) > 1 and row[0] == description]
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
			patch.object(report_access, "hub_report_access", return_value=True) as check_report,
		):
			self.assertTrue(workspace.hub_target_access(HubTarget("Report", "Application Audit Journal"), "open"))
			for element_type, target in (
				("Report", "Administrative Audit Journal"),
				("Page", "audit-export"),
				("Page", "audit-rotation"),
				("Page", "audit-snapshots"),
				("DocType", "Information Security Settings"),
			):
				with self.subTest(target=target):
					self.assertFalse(workspace.hub_target_access(HubTarget(element_type, target), "open"))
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

	def test_both_journals_offer_context_without_exposing_it_in_rows(self):
		context = {
			"result_code": "success",
			"subject_id": "00000000-0000-4000-8000-000000000001",
			"target_id": "00000000-0000-4000-8000-000000000002",
			"trace_id": "0123456789abcdef0123456789abcdef",
			"gateway_request_id": "synthetic-gateway-request",
		}
		enriched = {"event_id": "current", "details": {}, "context": context}
		minimal = {"event_id": "minimal", "details": {}, "context": {"result_code": "denied"}}
		for stream in workspace.REPORTS:
			with (
				self.subTest(stream=stream),
				patch.object(workspace, "can", return_value=False),
				patch.object(workspace, "_", str),
				patch.object(workspace, "read_audit_events", return_value={"rows": [enriched, minimal], "next_cursor": None}) as read,
			):
				columns, rows, _ = workspace.execute_journal(stream)
				self.assertIn("has_investigation_context", {column["fieldname"] for column in columns})
				self.assertIs(rows[0]["has_investigation_context"], True)
				self.assertNotIn("context", rows[0])
				self.assertIs(rows[1]["has_investigation_context"], True)
				read.assert_called_once_with(stream, {}, None)


	def test_standard_provisioning_registers_current_card_roles_descriptions_and_icons(self):
		from dinext_common.infosec import integration, settings
		from dinext_common.infosec import deletion, journal

		with (
			patch.object(deletion, "ensure_session_index"),
			patch.object(journal, "ensure_storage"),
			patch.object(settings, "ensure_roles") as roles,
			patch.object(workspace, "ensure_roles"),
			patch.object(workspace, "_ensure_hub_block"),
			patch.object(workspace, "_ensure_workspace_document"),
			patch.object(workspace, "register_hub_sections"),
			patch.object(workspace, "register_hub_items") as register,
			patch.object(frappe, "db", SimpleNamespace(exists=lambda *args: True)),
		):
			integration.provision()
		roles.assert_called_once_with()
		registered = {(row["element_type"], row["target"]): row for row in register.call_args.args[0]}
		for _, element, target, _, description, icon, action in workspace.CARDS:
			with self.subTest(target=target):
				row = registered[element, target]
				self.assertEqual(row["required_role"], settings.ACTION_ROLES.get(action))
				self.assertEqual((row["description"], row["icon"]), (description, icon))


class TestInformationSecurityCatalogProvision(FrappeTestCase):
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
		from dinext_common.infosec import integration, settings

		name = f"Security Provisioning {uuid4().hex[:8]}"
		with patch.object(workspace, "WORKSPACE", name):
			self.assertFalse(frappe.db.exists("Workspace", name))
			integration.provision()
			page = frappe.get_doc("Workspace", name)
			self.assertEqual({row.role for row in page.roles}, set(workspace.WORKSPACE_ROLES))
			self.assertEqual(page.custom_blocks[0].custom_block_name, workspace.HUB_BLOCK)
			self.assertEqual(page.icon, "es-line-lock")

			catalog = frappe.get_doc("Dinext Workspace Settings", name)
			self.assertEqual({row.role for row in catalog.roles}, set(workspace.WORKSPACE_ROLES))
			cards = {(row.element_type, row.target): row for row in catalog.items}
			self.assertEqual(len(catalog.items), len(workspace.CARDS))
			for _, element, target, _, description, icon, action in workspace.CARDS:
				with self.subTest(target=target):
					row = cards[element, target]
					self.assertEqual(row.required_role or None, settings.ACTION_ROLES.get(action))
					self.assertEqual((row.description, row.icon), (description, icon))

			card = cards["Report", "Application Audit Journal"]
			card.enabled = 0
			card.label = "Site audit report"
			card.description = "Site description"
			card.icon = ""
			card.section = "Site records"
			card.required_role = "Workspace Manager"
			catalog.set("roles", [{"role": "Workspace Manager"}])
			catalog.save(ignore_permissions=True)

			frappe.db.set_value("Workspace", name, {"content": "[]", "icon": "share"})
			for _ in range(2):
				integration.provision()

			page.reload()
			self.assertEqual((page.content, page.icon), ("[]", "share"))
			catalog.reload()
			self.assertEqual([row.role for row in catalog.roles], ["Workspace Manager"])
			self.assertEqual(len(catalog.items), len(workspace.CARDS))
			registered = [row for row in catalog.items if row.target == card.target]
			self.assertEqual([row.name for row in registered], [card.name])
			self.assertEqual(
				(registered[0].enabled, registered[0].label, registered[0].section,
				registered[0].required_role, registered[0].description, registered[0].icon or ""),
				(0, "Site audit report", "Site records", "Workspace Manager", "Site description", ""),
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
