import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe


class AuditTestCase(unittest.TestCase):
	def setUp(self):
		if not getattr(frappe.local, "site", None):
			translate = patch("frappe.translate.get_all_translations", return_value={})
			translate.start()
			self.addCleanup(translate.stop)
			flags = patch.object(
				frappe.local, "flags", frappe._dict(), create=not hasattr(frappe.local, "flags"),
			)
			flags.start()
			self.addCleanup(flags.stop)


class TestAuditPermissions(AuditTestCase):
	def test_four_standard_roles_grant_separate_operations(self):
		from dinext_common.infosec import settings

		grants = {
			"Information Security Auditor": {"workspace", "application", "administrative", "snapshot"},
			"Information Security Policy Manager": {"workspace", "policy"},
			"Information Security Archive Operator": {"workspace", "rotation"},
			"Information Security Audit Exporter": {"workspace", "export"},
		}
		self.assertEqual(set(settings.ROLES), set(grants))
		for role, actions in grants.items():
			with self.subTest(role=role), patch.object(settings, "_roles", return_value={role}):
				self.assertEqual({action for action in ("workspace", *settings.ACTION_ROLES) if settings.can(action)}, actions)

	def test_prerelease_roles_grant_no_audit_actions(self):
		from dinext_common.infosec import settings

		roles = (
			"Information Security User", "Information Security Audit Reader",
			"Information Security Admin Audit Reader", "Information Security Snapshot Reader",
		)
		for role in roles:
			with self.subTest(role=role), patch.object(settings, "_roles", return_value={role}):
				self.assertFalse(any(settings.can(action) for action in ("workspace", *settings.ACTION_ROLES)))

	def test_scope_matches_document_name_operation_and_role(self):
		from dinext_common.infosec import settings

		policy = SimpleNamespace(enabled=1, scope=[
			SimpleNamespace(
				target_kind="DocType", target_type="Project", target_name="Synthetic",
				operation="read", role="Project User",
			),
		])
		with (
			patch.object(settings, "get_settings", return_value=policy),
			patch.object(frappe.permissions, "get_roles", return_value=["Project User"]),
		):
			self.assertTrue(settings.matches_scope("DocType", "Project", "Synthetic", "read", user="a"))
			self.assertFalse(settings.matches_scope("DocType", "Project", "Another", "read", user="a"))
			self.assertFalse(settings.matches_scope("DocType", "Project", "Synthetic", "list", user="a"))
		with (
			patch.object(settings, "get_settings", return_value=policy),
			patch.object(frappe.permissions, "get_roles", return_value=["Desk User"]),
		):
			self.assertFalse(settings.matches_scope("DocType", "Project", "Synthetic", "read", user="a"))

	def test_saved_page_and_report_rules_match_native_navigation(self):
		from dinext_common.infosec import settings
		from dinext_common.infosec.access_events import request_target

		for kind, name, method, parameter in (
			("Page", "synthetic-page", "frappe.desk.desk_page.getpage", "name"),
			("Report", "Synthetic Report", "frappe.desk.query_report.run", "report_name"),
		):
			target = request_target(f"/api/method/{method}", "POST", {parameter: name})
			rule = SimpleNamespace(target_kind=kind, target_type=name, target_name=None, operation="read", role=None)
			policy = SimpleNamespace(enabled=1, scope=[rule])
			with self.subTest(kind=kind), patch.object(settings, "get_settings", return_value=policy):
				self.assertTrue(settings.matches_scope(target.kind, target.type, target.name, target.operation))
				self.assertFalse(settings.matches_scope(kind, "Another", None, "read"))
				self.assertFalse(settings.matches_scope(kind, name, None, "export"))
				self.assertFalse(settings.matches_scope(kind, name, name, kind.lower()))
				rule.operation = kind.lower()
				self.assertFalse(settings.matches_scope(kind, name, name, "read"))
				rule.operation = "read"
				rule.target_name = name
				self.assertFalse(settings.matches_scope(kind, name, name, "read"))

	def test_application_scoped_page_rule_matches_only_its_application(self):
		from dinext_common.infosec import settings

		rule = SimpleNamespace(target_kind="Page", target_type=None, target_name=None, operation="read",
			role=None, application="synthetic")
		policy = SimpleNamespace(enabled=1, scope=[rule])
		with (
			patch.object(settings, "get_settings", return_value=policy),
			patch.object(settings, "_target_application", side_effect=lambda kind, target: target.split("-")[0]),
		):
			self.assertTrue(settings.matches_scope("Page", "synthetic-page", None, "read"))
			self.assertFalse(settings.matches_scope("Page", "other-page", None, "read"))

	def test_scope_accepts_native_automatic_roles_without_granting_audit_actions(self):
		from dinext_common.infosec import settings

		rule = SimpleNamespace(target_kind="DocType", target_type="Project", target_name=None, operation="read")
		policy = SimpleNamespace(enabled=1, scope=[rule])
		with (
			patch.object(settings, "get_settings", return_value=policy),
			patch.object(settings, "_roles", return_value=set()),
			patch.object(frappe.permissions, "get_roles", side_effect={
				"desk@example.invalid": ["All", "Guest", "Desk User"],
				"web@example.invalid": ["All", "Guest"],
				"Guest": ["Guest"],
			}.__getitem__),
		):
			rule.role = "All"
			self.assertTrue(settings.matches_scope("DocType", "Project", "Example", "read", user="web@example.invalid"))
			self.assertFalse(settings.matches_scope("DocType", "Project", "Example", "read", user="Guest"))
			rule.role = "Desk User"
			self.assertTrue(settings.matches_scope("DocType", "Project", "Example", "read", user="desk@example.invalid"))
			self.assertFalse(settings.matches_scope("DocType", "Project", "Example", "read", user="web@example.invalid"))
			self.assertFalse(settings.can("workspace", "desk@example.invalid"))
			self.assertFalse(settings.can("policy", "desk@example.invalid"))

	def test_scope_rejects_noncanonical_page_and_report_fields(self):
		from dinext_common.infosec import settings

		for kind in ("Page", "Report"):
			rule = SimpleNamespace(target_kind=kind, application=None, target_type="Synthetic",
				target_name=None, operation="read", role=None)
			with self.subTest(kind=kind), patch.object(frappe, "db", SimpleNamespace(exists=lambda *args: True)):
				settings._validate_scope(SimpleNamespace(scope=[rule]))
				rule.target_name = "Synthetic"
				with self.subTest(field="target_name"), self.assertRaises(frappe.ValidationError):
					settings._validate_scope(SimpleNamespace(scope=[rule]))
				rule.target_name = None
				rule.operation = kind.lower()
				with self.subTest(field="operation"), self.assertRaises(frappe.ValidationError):
					settings._validate_scope(SimpleNamespace(scope=[rule]))

	def test_scope_metadata_is_unavailable_without_policy_role_and_settings_write(self):
		from dinext_common.infosec import settings

		for has_role, can_write in ((False, True), (True, False)):
			with (
				self.subTest(has_role=has_role, can_write=can_write),
				patch.object(settings, "can", return_value=has_role),
				patch.object(frappe, "has_permission", return_value=can_write),
				patch.object(frappe, "get_all", side_effect=AssertionError("Unauthorized metadata query")),
				self.assertRaises(frappe.PermissionError),
			):
				settings.search_scope_metadata("Role", "Synthetic")

	def test_scope_role_search_preserves_the_native_translated_results(self):
		from frappe.desk.search import PAGE_LENGTH_FOR_LINK_VALIDATION

		from dinext_common.infosec import settings

		names = [f"Configured Role {index:02d}" for index in range(60)] + [settings.ARCHIVE_ROLE]
		with (
			patch.object(settings, "can", return_value=True),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "get_all", side_effect=lambda _, **query: names[:query["limit_page_length"]]),
		):
			results = settings.search_scope_metadata("Role", "", page_len=PAGE_LENGTH_FOR_LINK_VALIDATION)
		self.assertIn((settings.ARCHIVE_ROLE,), results)

	def test_scope_metadata_filters_reports_by_reference_permission_and_effective_report_roles(self):
		from dinext_common.infosec import settings

		reports = (
			frappe._dict(name="Visible report", ref_doctype="Synthetic Project", report_type="Report Builder"),
			frappe._dict(name="Reassigned report", ref_doctype="Synthetic Project", report_type="Report Builder"),
			frappe._dict(name="Unpermitted source", ref_doctype="Private Object", report_type="Report Builder"),
		)

		def metadata(doctype, *, filters, **kwargs):
			if doctype == "Module Def" and filters == {"app_name": "test_app"}:
				return ["Synthetic"]
			if doctype == "Report" and filters.get("module") == ["in", ["Synthetic"]]:
				return reports
			if doctype == "Has Role" and filters.get("parenttype") == "Report":
				return ["Synthetic Reader"]
			self.fail(f"Unexpected scope metadata lookup for {doctype}: {filters}")

		with (
			patch.object(settings, "can", return_value=True),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "get_installed_apps", return_value=["test_app"]),
			patch.object(frappe, "db", SimpleNamespace(exists=Mock(return_value=True))),
			patch.object(frappe, "get_all", side_effect=metadata),
			patch.object(frappe.permissions, "get_all_perms", return_value=[
				frappe._dict(parent="Synthetic Project", permlevel=0, docstatus=0, report=1),
				frappe._dict(parent="Private Object", permlevel=0, docstatus=0, report=0),
			]),
			patch("frappe.core.doctype.custom_role.custom_role.get_custom_allowed_roles", side_effect=(
				lambda kind, name: ["System Manager"] if (kind, name) == ("report", "Reassigned report") else []
			)),
		):
			self.assertEqual(settings.search_scope_metadata(
				"Report", "", filters={"application": "test_app", "role": "Synthetic Reader"},
			), [("Visible report",)])
			self.assertEqual(settings.search_scope_metadata(
				"Report", "", filters={"application": "test_app", "role": "Synthetic Reader"}, as_autocomplete=True,
			), ["Visible report"])

	def test_scope_metadata_rejects_a_target_kind_outside_the_settings_allowlist(self):
		from dinext_common.infosec import settings

		with (
			patch.object(settings, "can", return_value=True),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "get_all", side_effect=AssertionError("Unexpected metadata query")),
		):
			self.assertEqual(settings.search_scope_metadata("User", ""), [])

	def test_scope_metadata_ignores_invalid_optional_filters(self):
		from dinext_common.infosec import settings

		with (
			patch.object(settings, "can", return_value=True),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "get_all", side_effect=AssertionError("Unexpected metadata query")),
		):
			self.assertEqual(settings.search_scope_metadata("Report", "", filters="{"), [])
			self.assertEqual(settings.search_scope_metadata("Report", "", filters="[]"), [])
			self.assertEqual(settings.search_scope_metadata("Report", "", filters={"application": []}), [])

	def test_invalid_custom_report_references_do_not_hide_other_report_suggestions(self):
		from dinext_common.infosec import settings

		cycle = frappe._dict(name="Cycle", report_type="Custom Report", reference_report="Cycle")
		missing = frappe._dict(name="Missing", report_type="Custom Report", reference_report="Removed")
		valid = frappe._dict(name="Visible", report_type="Report Builder", ref_doctype="Synthetic Project")
		valid_custom = frappe._dict(name="Saved", report_type="Custom Report", reference_report="Visible")
		metadata = {report.name: report for report in (cycle, missing, valid, valid_custom)}

		with (
			patch.object(settings, "can", return_value=True),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "db", SimpleNamespace(
				exists=Mock(return_value=True), get_value=lambda doctype, name, *args, **kwargs: metadata.get(name),
			)),
			patch.object(frappe, "get_all", side_effect=lambda doctype, **kwargs: (
				[cycle, missing, valid, valid_custom] if doctype == "Report" else ["Synthetic Reader"]
			)),
			patch.object(frappe.permissions, "get_all_perms", return_value=[
				frappe._dict(parent="Synthetic Project", permlevel=0, docstatus=0, report=1),
			]),
			patch("frappe.core.doctype.custom_role.custom_role.get_custom_allowed_roles", return_value=[]),
		):
			self.assertEqual(settings.search_scope_metadata("Report", "", filters={"role": "Synthetic Reader"}), [
				("Visible",), ("Saved",),
			])

	def test_revoked_stream_role_audits_and_rejects_before_loading_data(self):
		from dinext_common.infosec import management

		events = []
		with (
			patch.object(management.settings, "can", return_value=False),
			patch.object(management, "record_observation", side_effect=lambda event, **_: events.append(event)),
			patch.object(management.journal, "read_page", side_effect=AssertionError("Unauthorised read")),
			self.assertRaises(frappe.PermissionError),
		):
			management.read_audit_events("application")
		self.assertEqual([(event.kind, event.outcome) for event in events], [("journal.read", "denied")])

	def test_records_export_before_release_and_blocks_if_audit_is_unavailable(self):
		from dinext_common.infosec import management
		from dinext_common.infosec.recorder import AuditUnavailable

		with (
			patch.object(
				management.settings, "can", side_effect=lambda action: action in {"export", "administrative"},
			),
			patch.object(frappe, "get_doc", return_value=SimpleNamespace(
				disabled=0, ref_doctype="Report", is_permitted=lambda: True,
			)),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(management.journal, "read_page", return_value={"rows": [], "next_cursor": None}),
			patch.object(management, "record_observation", side_effect=AuditUnavailable),
			self.assertRaises(AuditUnavailable),
		):
			management.export_audit_events("administrative")

	def test_journal_export_selection_is_stable_across_pages_and_bound_to_user(self):
		from dinext_common.infosec import management

		with (
			patch.object(management, "authorize"),
			patch.object(frappe.local, "session", frappe._dict(user="reader", sid="Guest"),
				create=not hasattr(frappe.local, "session")),
			patch.object(frappe.local, "conf", frappe._dict(getattr(frappe.local, "conf", {}),
				encryption_key="synthetic-site-key"),
				create=not hasattr(frappe.local, "conf")),
			patch.object(management.journal, "read_page", side_effect=[
				{"rows": [{"event_id": "row-1"}], "next_cursor": "next"},
				{"rows": [], "next_cursor": None},
				{"rows": [], "next_cursor": None},
				{"rows": [], "next_cursor": None},
			]),
			patch.object(management, "record_observation") as record,
		):
			filters = {"target_name": "synthetic-private-target", "from_date": "2026-01-01", "to_date": "2026-01-31"}
			management.export_audit_events("application", filters | {"target_name": " synthetic-private-target ", "limit": 1})
			management.export_audit_events("application", frappe.as_json(filters | {"limit": 5}), "next")
			management.export_audit_events("application", filters | {"target_name": "different-private-target"})
			frappe.local.session.user = "different-reader"
			management.export_audit_events("application", filters)
		events = [call.args[0] for call in record.call_args_list]
		exports = [getattr(event, "context", {}).get("export", {}) for event in events]
		self.assertEqual([item.get("row_count") for item in exports], [1, 0, 0, 0])
		for item in exports:
			self.assertEqual(set(item), {"report_type", "format", "row_count", "selection_id"})
			self.assertEqual((item["report_type"], item["format"]), ("audit_journal", "JSON"))
			self.assertRegex(item["selection_id"], r"^[0-9a-f]{64}$")
		first, second, changed_filter, changed_user = [item["selection_id"] for item in exports]
		self.assertEqual(first, second)
		self.assertNotEqual(first, changed_filter)
		self.assertNotEqual(first, changed_user)
		self.assertNotIn("synthetic-private-target", repr(events))


	def test_export_role_requires_the_selected_stream_and_audits_one_denial(self):
		from dinext_common.infosec import management

		events = []
		with (
			patch.object(management.settings, "can", side_effect=lambda action: action in {"export", "application"}),
			patch.object(management, "record_observation", side_effect=lambda event, **_: events.append(event)),
			patch.object(management.journal, "read_page", side_effect=AssertionError("Unauthorised export")),
			self.assertRaises(frappe.PermissionError),
		):
			management.export_audit_events("administrative")
		self.assertEqual([(event.kind, event.outcome) for event in events], [("journal.export", "denied")])
		self.assertEqual(events[0].details["stream"], "administrative")
		self.assertEqual(getattr(events[0], "context", {}).get("export"), {
			"report_type": "audit_journal", "format": "JSON",
		})

	def test_native_report_permissions_apply_to_journal_read_and_export(self):
		from dinext_common.infosec import management
		from dinext_common.infosec.workspace import REPORTS

		for read in (management.read_audit_events, management.export_audit_events):
			for disabled, report_role, report_permission in ((1, True, True), (0, False, True), (0, True, False)):
				with (
					self.subTest(read=read.__name__, disabled=disabled, report_role=report_role, report_permission=report_permission),
					patch.object(management.settings, "can", return_value=True),
					patch.object(frappe, "get_doc", return_value=SimpleNamespace(
						disabled=disabled, ref_doctype="Report", is_permitted=lambda: report_role,
					)) as load,
					patch.object(frappe, "has_permission", return_value=report_permission),
					patch.object(management.journal, "read_page") as read_page,
					patch.object(management, "record_observation") as record,
				):
					with self.assertRaises(frappe.PermissionError):
						read("application")
					load.assert_called_once_with("Report", REPORTS["application"])
					read_page.assert_not_called()
					record.assert_called_once()
					self.assertEqual(record.call_args.args[0].outcome, "denied")


class TestAuditMaintenance(AuditTestCase):
	def test_rotation_retry_does_not_mark_the_successor_as_pending(self):
		from dinext_common.infosec import management

		with (
			patch.object(management, "authorize"),
			patch.object(management.settings, "get_settings", return_value=SimpleNamespace(archive_adapter="synthetic")),
			patch.object(management.journal, "generation_state", return_value={"name": "sealed-generation"}),
			patch.object(management.rotation, "seal_generation", return_value={"generation": "successor", "status": "open"}),
			patch.object(management, "record_change") as change,
			patch.object(management, "record_observation") as observe,
		):
			self.assertEqual(management.request_rotation("application", "retry")["generation"], "successor")
		change.assert_not_called()
		event = observe.call_args.args[0]
		self.assertEqual(event.details["generation"], "sealed-generation")
		self.assertEqual(event.details["phase"], "generation_advanced")

	def test_snapshot_retention_changes_are_included_in_the_policy_event(self):
		from dinext_common.infosec import settings
		from dinext_common.infosec.events import clean_details, event_definition

		before = settings.policy_values(frappe._dict(snapshot_retention_days=0))
		after = settings.policy_values(frappe._dict(snapshot_retention_days=90))
		_, fields = event_definition("policy.change")
		details = clean_details({"changes": [
			{"field": field, "before": before[field], "after": value}
			for field, value in after.items() if before[field] != value
		]}, fields)
		self.assertEqual(details["changes"], [{"field": "snapshot_retention_days", "before": 0, "after": 90}])

	def test_snapshot_retention_accepts_an_empty_value_or_whole_days(self):
		from dinext_common.infosec import management, settings

		doc = frappe._dict(
			retention_days=180, generation_max_events=5000, integrity_interval_minutes=60,
			scope=[], archive_doctypes=[], sources=[], event_types=[],
		)
		with patch.object(management, "authorize"), patch.object(frappe, "get_hooks", return_value={}):
			for value in (None, "", 0, "90", 36500):
				with self.subTest(value=value):
					doc.snapshot_retention_days = value
					settings.validate_settings(doc)
			for value in (-1, 1.5, "invalid", 36501):
				with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
					doc.snapshot_retention_days = value
					settings.validate_settings(doc)

	def test_invalid_archive_acknowledgments_do_not_confirm_data(self):
		from dinext_common.infosec import rotation

		manifest = {"digest": "a" * 64, "count": 1}
		for receipt in (None, {"digest": "b" * 64, "count": 1, "receipt": "example"}, {
			"digest": "a" * 64, "count": 2, "receipt": "example",
		}, {"digest": "a" * 64, "count": 1, "receipt": ""}):
			self.assertIsNone(rotation._verified_receipt(manifest, receipt))
		self.assertEqual(rotation._verified_receipt(
			manifest, {"digest": "a" * 64, "count": 1, "receipt": "receipt-1"},
		), "receipt-1")


class TestAuditCollectorDispatch(AuditTestCase):
	def test_maintenance_dispatches_collection_without_waiting_for_the_receiver(self):
		from dinext_common.infosec import rotation, settings

		for adapter, queue in ((None, None), ("https_collector", None), ("custom", "audit_delivery")):
			with self.subTest(adapter=adapter, queue=queue):
				policy = frappe._dict(collector_adapter=adapter)
				conf = frappe._dict(information_security_collector_queue=queue)
				with (
					patch.object(frappe.local, "conf", conf, create=not hasattr(frappe.local, "conf")),
					patch.object(settings, "get_settings", return_value=policy),
					patch.object(rotation, "replay_reserve"),
					patch.object(rotation, "_maintain_stream"),
					patch.object(rotation, "check_integrity") as integrity,
					patch.object(rotation, "purge_retained_generations"),
					patch.object(rotation, "_purge_snapshots"),
					patch.object(rotation, "collect") as collect,
					patch.object(frappe, "enqueue") as enqueue,
				):
					rotation.maintain_audit()
				collect.assert_not_called()
				integrity.assert_called_once()
				if adapter:
					enqueue.assert_called_once_with(
						rotation.collect_configured_events, queue=queue or "long", timeout=20,
						job_id="information_security.collector", deduplicate=True, enqueue_after_commit=True,
					)
				else:
					enqueue.assert_not_called()

	def test_collector_worker_reloads_the_adapter_setting(self):
		from dinext_common.infosec import rotation, settings

		for configured in (None, "new-adapter"):
			with (
				self.subTest(configured=configured),
				patch.object(settings, "get_settings", return_value=frappe._dict(collector_adapter=configured)),
				patch.object(rotation, "collect") as collect,
			):
				rotation.collect_configured_events()
				if configured:
					collect.assert_called_once_with(configured)
				else:
					collect.assert_not_called()


class TestAuditMaintenanceSite(unittest.TestCase):
	def setUp(self):
		from contextlib import nullcontext

		from dinext_common.infosec import journal

		if not getattr(frappe.local, "site", None):
			self.skipTest("Requires the Frappe site")
		self.journal = journal
		frappe.db.savepoint("synthetic_audit_maintenance")
		self.addCleanup(frappe.db.rollback, save_point="synthetic_audit_maintenance")
		connection_boundary = patch.object(journal, "independent_transaction", side_effect=nullcontext)
		connection_boundary.start()
		self.addCleanup(connection_boundary.stop)

	def test_bad_archive_leaves_original_intact_then_confirmed_archive_opens_with_marker(self):
		from uuid import uuid4

		from dinext_common.infosec import recorder, rotation

		stream = "application"
		old = self.journal.generation_state(stream)
		if old["status"] != "Open":
			self.skipTest("Requires a synthetic site with an open application journal")
		key = uuid4().hex
		event = recorder.make_event("object.access", "denied", actor="Guest", target_name=key)
		recorder.record_change(event, force=True)
		# Put the synthetic event first even if the bench contains an unrelated queue.
		frappe.db.set_value(self.journal.INTAKE, event.event_id, "accepted_at", "1970-01-01 00:00:00",
			update_modified=False)
		self.journal.drain(stream, limit=1)

		after = rotation.seal_generation(stream, "Administrator", "synthetic rotation", "synthetic")
		overlap = rotation.seal_generation(stream, "Administrator", "simultaneous rotation", "synthetic")
		self.assertEqual((after["generation"], overlap["generation"]), (old["name"], old["name"]))
		later = recorder.make_event("object.access", "success", actor="Guest", target_name=key)
		recorder.record_change(later, force=True)
		with patch.object(rotation.settings, "adapter", return_value=lambda *_: None):
			self.assertFalse(rotation._archive(stream))
			self.assertEqual(rotation.status(stream)["status"], "archive_unconfirmed")
			self.assertEqual(self.journal.drain(stream), 0)

		def verify(manifest, records):
			self.assertIn(event.event_id, [row["event_id"] for row in records])
			self.assertNotIn(later.event_id, [row["event_id"] for row in records])
			self.assertEqual(manifest["reason"], "synthetic rotation")
			return {"digest": manifest["digest"], "count": len(records), "receipt": "synthetic-receipt"}

		with patch.object(rotation.settings, "adapter", return_value=verify):
			self.assertTrue(rotation._archive(stream))
		state = rotation.status(stream)
		self.assertEqual(state["archived_generation"], old["name"])
		self.assertEqual(state["receipt"], "synthetic-receipt")
		marker = frappe.db.get_value(self.journal.JOURNALS[stream], {
			"generation": state["generation"], "event_sequence": 1,
		}, "kind")
		self.assertEqual(marker, "journal.rotation")
		self.assertEqual(
			self.journal.read_page(stream, {"event_id": event.event_id})["rows"][0]["generation"], old["name"],
		)
		self.assertEqual(frappe.db.get_value(self.journal.INTAKE, later.event_id, "status"), "Pending")

	def test_retention_keeps_the_exact_cutoff_and_only_removes_older_archived_generations(self):
		from datetime import datetime, timedelta, timezone
		from uuid import uuid4

		from dinext_common.infosec import rotation

		now = datetime(2001, 6, 30, tzinfo=timezone.utc)
		cutoff = now - timedelta(days=180)
		names = []
		for age, status in ((-1, "Archived"), (0, "Archived"), (1, "Archived"), (-10, "Sealed")):
			name = f"synthetic-{uuid4().hex}"
			names.append(name)
			occurred_at = self.journal._db_time(cutoff + timedelta(seconds=age))
			self.journal.insert_row(self.journal.GENERATION, name, {
				"stream": "application", "status": status, "last_occurred_at": occurred_at, "sealed_at": occurred_at,
			})
		rotation.purge_retained_generations(180, now=now)
		states = [frappe.db.get_value(self.journal.GENERATION, name, "status") for name in names]
		self.assertEqual(states, ["Expired", "Archived", "Archived", "Sealed"])

	def test_snapshot_retention_uses_its_own_policy_and_utc_cutoff(self):
		from datetime import datetime, timedelta, timezone
		from uuid import uuid4

		from dinext_common.infosec import deletion, rotation, settings

		now = datetime(2001, 6, 30, 19, 30, tzinfo=timezone.utc)
		cutoff = now - timedelta(days=90)
		names = [f"synthetic-{uuid4().hex}" for _ in range(3)]
		for name, age in zip(names, (-1, 0, 1), strict=True):
			self.journal.insert_row(deletion.SNAPSHOT, name, {
				"deleted_at": self.journal._db_time(cutoff + timedelta(microseconds=age)),
			})

		def remaining():
			return [name for name in names if frappe.db.exists(deletion.SNAPSHOT, name)]

		frappe.db.delete("Singles", {"doctype": settings.SETTINGS, "field": "snapshot_retention_days"})
		rotation._purge_snapshots(0, now)
		self.assertEqual(remaining(), names)

		frappe.db.set_single_value(settings.SETTINGS, "snapshot_retention_days", 0, update_modified=False)
		rotation._purge_snapshots(0, now)
		self.assertEqual(remaining(), names)

		frappe.db.set_single_value(settings.SETTINGS, "snapshot_retention_days", 180, update_modified=False)
		rotation._purge_snapshots(90, now)
		self.assertEqual(remaining(), names)

		frappe.db.set_single_value(settings.SETTINGS, "snapshot_retention_days", 90, update_modified=False)
		with (
			patch.object(rotation, "utc_now", return_value=now),
			patch.object(rotation, "_maintain_stream"),
			patch.object(rotation, "purge_retained_generations"),
			patch.object(rotation, "check_integrity"),
			patch.object(rotation, "collect"),
			patch.object(rotation, "replay_reserve"),
		):
			rotation.maintain_audit()
		self.assertEqual(remaining(), names[1:])

	def test_rotation_request_changes_only_the_pending_adapter_and_ignores_old_attempts(self):
		from dinext_common.infosec import management, rotation, settings

		stream = "application"
		original = self.journal.generation_state(stream)
		if original["status"] != "Open":
			self.skipTest("Requires a synthetic site with an open application journal")
		rotation.seal_generation(stream, "Administrator", "original seal", "retired")
		retired = self.journal.generation_state(stream)
		records = rotation._records(retired)
		manifest = rotation._manifest(retired, records)
		with patch.object(settings, "adapter", side_effect=frappe.ValidationError):
			self.assertFalse(rotation._archive(stream))
		self.assertEqual(rotation.status(stream)["status"], "archive_unavailable")

		def replacement(payload, rows):
			self.assertEqual(payload, manifest)
			self.assertEqual(rows, records)
			return {"count": payload["count"], "digest": payload["digest"], "receipt": "replacement-receipt"}

		policy = SimpleNamespace(archive_adapter="replacement")
		with (
			patch.object(settings, "get_settings", return_value=policy),
			patch.object(settings, "can", side_effect=lambda action: action == "rotation"),
			patch.object(settings, "adapter", return_value=replacement),
		):
			state = management.request_rotation(stream, "use the approved replacement")
			self.assertEqual((state["generation"], state["status"]), (original["name"], "sealed"))
			self.assertEqual(self.journal.generation_state(stream)["archive_adapter"], "replacement")
			rotation._archive_failed(retired, "archive_unavailable")
			rotation._confirm_archive(retired, manifest, "delayed-receipt")
			self.assertEqual(rotation.status(stream)["status"], "sealed")

			policy.archive_adapter = "retired"
			management.request_rotation(stream, "retry with the restored original adapter")
			rotation._archive_failed(retired, "archive_unavailable")
			self.assertFalse(rotation._confirm_archive(retired, manifest, "superseded-receipt"))
			self.assertEqual(rotation.status(stream)["status"], "sealed")

			policy.archive_adapter = "replacement"
			management.request_rotation(stream, "switch back to the replacement")
			self.assertTrue(rotation._archive(stream))

		state = rotation.status(stream)
		self.assertEqual(state["archived_generation"], original["name"])
		self.assertEqual(state["receipt"], "replacement-receipt")

	def test_collector_retries_the_original_identifier_after_outage(self):
		from uuid import uuid4

		from dinext_common.infosec import recorder, rotation

		event = recorder.make_event("object.access", "success", actor="Guest", target_name=uuid4().hex)
		recorder.record_change(event, force=True)
		frappe.db.set_value(self.journal.INTAKE, event.event_id, "accepted_at", "1970-01-01 00:00:00",
			update_modified=False)

		def unavailable(payload):
			self.assertEqual(payload["event_id"], event.event_id)
			raise ConnectionError

		with patch.object(rotation.settings, "adapter", return_value=unavailable):
			self.assertEqual(rotation.collect("synthetic", limit=1), 0)
		self.assertIsNone(frappe.db.get_value(self.journal.INTAKE, event.event_id, "collected_at"))

		def available(payload):
			self.assertEqual(payload["event_id"], event.event_id)
			return {"event_id": event.event_id}

		with patch.object(rotation.settings, "adapter", return_value=available):
			self.assertEqual(rotation.collect("synthetic", limit=1), 1)
		self.assertIsNotNone(frappe.db.get_value(self.journal.INTAKE, event.event_id, "collected_at"))

	def test_integrity_results_are_audited_and_policy_change_clears_previous_result(self):
		from datetime import datetime, timedelta, timezone

		from dinext_common.infosec import rotation, settings

		now = datetime(2026, 1, 2, tzinfo=timezone.utc)
		frappe.db.set_value(self.journal.STATE, "integrity", {"status": None, "checked_at": None},
			update_modified=False)
		policy = settings.get_settings()
		policy.integrity_adapter = "synthetic"
		policy.integrity_components = "document-store"
		policy.integrity_interval_minutes = 60
		with (
			patch.object(settings, "get_settings", return_value=policy),
			patch.object(settings, "adapter", return_value=lambda _: {"document-store": False}),
		):
			self.assertTrue(rotation.check_integrity(policy, now=now))
			self.assertFalse(rotation.check_integrity(policy, now=now + timedelta(minutes=59)))
		self.assertEqual(rotation.integrity_status(), {"status": "failure", "checked_at": "2026-01-02T00:00:00+00:00"})

		previous = frappe.copy_doc(policy)
		policy.integrity_components = "application-files"
		policy._doc_before_save = previous
		settings.record_settings_change(policy)
		self.assertEqual(rotation.integrity_status(), {"status": "pending", "checked_at": None})


class TestAuditConcurrentRotation(unittest.TestCase):
	def test_simultaneous_requests_return_the_same_sealed_generation(self):
		from concurrent.futures import ThreadPoolExecutor
		from threading import Barrier
		from uuid import uuid4

		from dinext_common.infosec import journal, rotation

		site = getattr(frappe.local, "site", None)
		if not site:
			self.skipTest("Requires the Frappe site")
		sites_path = str(Path(frappe.local.site_path).resolve().parent)
		stream = f"synthetic-{uuid4().hex}"
		at_barrier = Barrier(2, timeout=10)

		def request(reason):
			frappe.init(site=site, sites_path=sites_path)
			frappe.connect()
			try:
				expected = journal.generation_state(stream)["name"]
				at_barrier.wait()
				state = rotation.seal_generation(
					stream, "Administrator", reason, "synthetic", expected_generation=expected,
				)
				frappe.db.commit()
				return state["generation"]
			finally:
				frappe.destroy()

		with patch.object(journal, "JOURNALS", journal.JOURNALS | {stream: journal.JOURNALS["application"]}):
			with journal.independent_transaction():
				generation = journal.open_generation(stream, 1)
				journal.insert_row(journal.STATE, stream, {"generation": generation})
			try:
				with ThreadPoolExecutor(max_workers=2) as workers:
					results = list(workers.map(request, ("synthetic first", "synthetic second")))
				self.assertEqual(results, [generation, generation])
				with journal.independent_transaction():
					stored = journal.generation_state(stream)
					self.assertEqual(stored["status"], "Sealed")
					self.assertIn(stored["reason"], {"synthetic first", "synthetic second"})
			finally:
				with journal.independent_transaction():
					frappe.db.delete(journal.STATE, {"name": stream})
					frappe.db.delete(journal.GENERATION, {"name": generation})
