import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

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
	def test_roles_are_independent(self):
		from dinext_common.infosec import settings

		with patch.object(settings, "_roles", return_value={settings.APP_READER}):
			self.assertTrue(settings.can("application", "reader@example.invalid"))
			self.assertTrue(settings.can("workspace", "reader@example.invalid"))
			for action in ("administrative", "policy", "rotation", "snapshot", "export"):
				self.assertFalse(settings.can(action, "reader@example.invalid"))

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
			patch.object(settings, "_roles", return_value={"Project User"}),
		):
			self.assertTrue(settings.matches_scope("DocType", "Project", "Synthetic", "read", user="a"))
			self.assertFalse(settings.matches_scope("DocType", "Project", "Another", "read", user="a"))
			self.assertFalse(settings.matches_scope("DocType", "Project", "Synthetic", "list", user="a"))
		with (
			patch.object(settings, "get_settings", return_value=policy),
			patch.object(settings, "_roles", return_value={"System User"}),
		):
			self.assertFalse(settings.matches_scope("DocType", "Project", "Synthetic", "read", user="a"))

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
			patch.object(management.journal, "read_page", return_value={"rows": [], "next_cursor": None}),
			patch.object(management, "record_observation", side_effect=AuditUnavailable),
			self.assertRaises(AuditUnavailable),
		):
			management.export_audit_events("administrative")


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


class TestAuditMaintenance(AuditTestCase):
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
