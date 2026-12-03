import tempfile
import unittest
from contextlib import nullcontext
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


class TestAuditEventCatalog(AuditTestCase):
	def test_retry_identity_and_fingerprint_are_stable_across_request_ids(self):
		from dinext_common.infosec.recorder import make_event

		first = make_event(
			"output.delivered", "success", actor="synthetic@example.invalid", source="application",
			target_type="Project", target_name="Synthetic", details={"format": "pdf"},
			external_id="delivery-1", request_id="request-1",
		)
		retry = make_event(
			"output.delivered", "success", actor="synthetic@example.invalid", source="application",
			target_type="Project", target_name="Synthetic", details={"format": "pdf"},
			external_id="delivery-1", request_id="request-2",
		)
		self.assertEqual(first.event_id, retry.event_id)
		self.assertEqual(first.fingerprint, retry.fingerprint)

	def test_catalog_rejects_untrusted_fields_and_sources(self):
		from dinext_common.infosec.recorder import make_event

		with self.assertRaises(frappe.ValidationError):
			make_event("session.login", "success", actor="Guest", details={"password": "synthetic"})
		with self.assertRaises(frappe.ValidationError):
			make_event("session.login", "success", actor="Guest", source="unregistered")
		with self.assertRaises(frappe.ValidationError):
			make_event(
				"identity.password", "success", actor="Administrator",
				details={"changes": [{"field": "password", "before": "synthetic", "after": ""}]},
			)

	def test_event_projects_utc_and_only_safe_mechanism_metadata(self):
		from dinext_common.infosec.recorder import make_event

		event = make_event(
			"session.second_factor", "pending", actor="Guest",
			occurred_at="2026-01-02T05:04:05+03:00",
			details={"login": "synthetic@example.invalid", "factor": "totp", "phase": "challenge"},
		)
		self.assertEqual(event.occurred_at.isoformat(), "2026-01-02T02:04:05+00:00")
		self.assertEqual(event.details, {
			"login": "synthetic@example.invalid", "factor": "totp", "phase": "challenge",
		})


class TestAuditReserve(AuditTestCase):
	def test_unavailable_independent_connection_fsyncs_and_replays_once(self):
		from dinext_common.infosec import recorder

		event = recorder.make_event(
			"object.access", "denied", actor="Guest", target_type="Project",
			target_name="Synthetic", external_id="observation-1", details={"operation": "read"},
		)
		with tempfile.TemporaryDirectory() as directory:
			with patch.object(recorder, "_spool_path", return_value=Path(directory) / "audit"):
				with patch.object(recorder, "_write_independently", side_effect=OSError):
					self.assertEqual(recorder.record_observation(event, force=True), event.event_id)
					self.assertEqual(recorder.record_observation(event, force=True), event.event_id)
					self.assertEqual(list(recorder._spool_path().glob("*.json")), [
						recorder._spool_path() / (event.event_id + ".json"),
					])
				replayed = []
				with patch.object(recorder, "_write_independently", side_effect=replayed.append):
					self.assertEqual(recorder.replay_reserve(), 1)
					self.assertEqual(recorder.replay_reserve(), 0)
				self.assertEqual([saved.event_id for saved in replayed], [event.event_id])

	def test_conflicting_reserve_retry_and_both_paths_unavailable(self):
		from dinext_common.infosec import recorder

		first = recorder.make_event("object.access", "denied", actor="Guest", external_id="observation-2")
		conflict = recorder.make_event("object.access", "success", actor="Guest", external_id="observation-2")
		with tempfile.TemporaryDirectory() as directory:
			with patch.object(recorder, "_spool_path", return_value=Path(directory) / "audit"):
				with patch.object(recorder, "_write_independently", side_effect=OSError):
					recorder.record_observation(first, force=True)
					with self.assertRaises(recorder.AuditConflict):
						recorder.record_observation(conflict, force=True)
			reserve_parent = Path(directory) / "regular-file"
			reserve_parent.touch()
			with (
				patch.object(recorder, "_spool_path", return_value=reserve_parent / "audit"),
				patch.object(recorder, "_write_independently", side_effect=OSError),
				self.assertRaises(recorder.AuditUnavailable),
			):
				recorder.record_observation(first, force=True)


class TestAuditLookup(AuditTestCase):
	def test_committed_delivery_is_returned_by_database_lookup(self):
		from dinext_common.infosec import journal, recorder

		delivery = recorder.make_event(
			"output.delivered", "success", actor="Guest", target_type="Project", target_name="Synthetic",
			details={"format": "pdf"},
		)
		row = journal._event_values(delivery) | {"status": "Pending", "stream": "application"}
		database = SimpleNamespace(get_value=lambda *args, **kwargs: row)
		with (
			patch.object(journal, "independent_transaction", return_value=nullcontext()),
			patch.object(frappe.local, "db", database, create=True),
		):
			self.assertEqual(journal.get_event(delivery.event_id), delivery)

	def test_lookup_reads_confirmed_delivery_from_reserve_when_database_is_down(self):
		from dinext_common.infosec import journal, recorder

		delivery = recorder.make_event(
			"output.delivered", "success", actor="Guest", target_type="Project", target_name="Synthetic",
			details={"format": "pdf"},
		)
		with (
			tempfile.TemporaryDirectory() as path,
			patch.object(recorder, "_spool_path", return_value=Path(path) / "audit"),
			patch.object(journal, "independent_transaction", side_effect=ConnectionError("Synthetic database loss")),
		):
			recorder.record_observation(delivery, force=True)
			self.assertEqual(journal.get_event(delivery.event_id), delivery)

	def test_lookup_cannot_confirm_absence_when_database_is_down(self):
		from dinext_common.infosec import journal, recorder

		with (
			tempfile.TemporaryDirectory() as path,
			patch.object(recorder, "_spool_path", return_value=Path(path) / "audit"),
			patch.object(journal, "independent_transaction", side_effect=ConnectionError("Synthetic database loss")),
			self.assertRaises(recorder.AuditUnavailable) as unavailable,
		):
			journal.get_event("a" * 32)
		self.assertEqual(unavailable.exception.http_status_code, 503)

	def test_lookup_returns_none_when_both_storages_confirm_absence(self):
		from dinext_common.infosec import journal, recorder

		database = SimpleNamespace(get_value=lambda *args, **kwargs: None)
		with (
			tempfile.TemporaryDirectory() as path,
			patch.object(recorder, "_spool_path", return_value=Path(path) / "audit"),
			patch.object(journal, "independent_transaction", return_value=nullcontext()),
			patch.object(frappe.local, "db", database, create=True),
		):
			self.assertIsNone(journal.get_event("a" * 32))


class TestAuditJournalSite(unittest.TestCase):
	def setUp(self):
		from dinext_common.infosec import journal

		if not getattr(frappe.local, "site", None):
			self.skipTest("Requires the Frappe site")
		self.journal = journal

	def test_mutation_rolls_back_and_observation_survives_on_independent_connection(self):
		from uuid import uuid4

		from dinext_common.infosec import recorder

		confirmed = recorder.make_event(
			"identity.user", "success", actor="Administrator", target_type="User",
			target_name="synthetic@example.invalid", external_id=uuid4().hex,
			details={"operation": "create"},
		)
		denied = recorder.make_event(
			"object.access", "denied", actor="Guest", target_type="Project",
			target_name="Synthetic", external_id=uuid4().hex, details={"operation": "read"},
		)
		frappe.db.savepoint("synthetic_audit_mutation")
		try:
			recorder.record_change(confirmed, force=True)
			recorder.record_observation(denied, force=True)
			frappe.db.rollback(save_point="synthetic_audit_mutation")
			with self.journal.independent_transaction():
				self.assertIsNone(self.journal.get_event(confirmed.event_id))
				self.assertEqual(self.journal.get_event(denied.event_id).outcome, "denied")
		finally:
			with self.journal.independent_transaction():
				frappe.db.delete(self.journal.INTAKE, {"name": denied.event_id})

	def test_committed_pending_retry_is_queryable_and_conflicting_retry_is_denied(self):
		from uuid import uuid4

		from dinext_common.infosec import recorder

		key = uuid4().hex
		persisted = recorder.make_event(
			"output.delivered", "success", actor="synthetic@example.invalid",
			target_type="Project", target_name=key, external_id=key, details={"format": "pdf"},
		)
		conflict = recorder.make_event(
			"output.delivered", "failure", actor="synthetic@example.invalid",
			target_type="Project", target_name=key, external_id=key, details={"format": "pdf"},
		)
		try:
			self.assertEqual(recorder.record_observation(persisted, force=True), persisted.event_id)
			self.assertEqual(recorder.record_observation(persisted, force=True), persisted.event_id)
			with self.assertRaises(recorder.AuditConflict):
				recorder.record_observation(conflict, force=True)
			with self.journal.independent_transaction():
				rows = self.journal.read_page("application", {"event_id": persisted.event_id})["rows"]
				self.assertEqual([row["event_id"] for row in rows], [persisted.event_id])
				self.assertEqual(rows[0]["details"], {"format": "pdf"})
				self.assertEqual(rows[0]["site"], frappe.local.site)
		finally:
			with self.journal.independent_transaction():
				frappe.db.delete(self.journal.JOURNALS["application"], {"name": persisted.event_id})
				frappe.db.delete(self.journal.INTAKE, {"name": persisted.event_id})

	def test_page_cursor_is_stable_when_events_share_an_occurrence_time(self):
		from uuid import uuid4

		from dinext_common.infosec import recorder

		target = uuid4().hex
		frappe.db.savepoint("synthetic_audit_pagination")
		try:
			ids = [
				recorder.record_change(recorder.make_event(
					"object.access", "success", actor="Guest", target_type="Project", target_name=target,
					occurred_at="2026-01-02T00:00:00+00:00",
				), force=True)
				for _ in range(3)
			]
			filters = {"target_name": target, "limit": 2}
			page = self.journal.read_page("application", filters)
			remainder = self.journal.read_page("application", filters, page["next_cursor"])
			self.assertEqual(
				[row["event_id"] for row in page["rows"] + remainder["rows"]], sorted(ids, reverse=True),
			)
			self.assertIsNone(remainder["next_cursor"])
		finally:
			frappe.db.rollback(save_point="synthetic_audit_pagination")
