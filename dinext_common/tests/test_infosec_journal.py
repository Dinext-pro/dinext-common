import tempfile
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import frappe


def _patch_local(field, value):
	return patch.object(frappe.local, field, value, create=not hasattr(frappe.local, field))


class AuditTestCase(unittest.TestCase):
	def setUp(self):
		config = frappe._dict(getattr(frappe.local, "conf", {}), information_security_spool_path=None)
		configure = _patch_local("conf", config)
		configure.start()
		self.addCleanup(configure.stop)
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
	def setUp(self):
		super().setUp()
		session = _patch_local("session", frappe._dict(user="Guest", sid="Guest"))
		session.start()
		self.addCleanup(session.stop)

		if not getattr(frappe.local, "site", None):
			site = _patch_local("site", "reserve.example.invalid")
			site.start()
			self.addCleanup(site.stop)

	def test_configured_reserve_is_per_site_even_for_identical_event_ids(self):
		from dinext_common.infosec import recorder

		with (
			tempfile.TemporaryDirectory() as directory,
			_patch_local("conf", frappe._dict(information_security_spool_path=directory)),
		):
			with (
				_patch_local("site", "first.example.invalid"),
				patch.object(recorder, "_write_independently", side_effect=OSError),
			):
				first = recorder.make_event("object.access", "denied", actor="Guest", external_id="shared-id")
				recorder.record_observation(first, force=True)
			with _patch_local("site", "second.example.invalid"):
				second = recorder.make_event("object.access", "success", actor="Guest", external_id="shared-id")
				self.assertEqual(first.event_id, second.event_id)
				self.assertIsNone(recorder.reserve_event(first.event_id))
				with patch.object(recorder, "_write_independently") as recovered:
					self.assertEqual(recorder.replay_reserve(), 0)
					recovered.assert_not_called()
				with patch.object(recorder, "_write_independently", side_effect=OSError):
					recorder.record_observation(second, force=True)
				self.assertEqual(recorder.reserve_event(second.event_id), second)
				with patch.object(recorder, "_write_independently") as recovered:
					self.assertEqual(recorder.replay_reserve(), 1)
					recovered.assert_called_once_with(second)
			with _patch_local("site", "first.example.invalid"):
				self.assertEqual(recorder.reserve_event(first.event_id), first)
			self.assertEqual(list(Path(directory).glob("*.json")), [])

	def test_configured_reserve_ignores_the_unscoped_directory(self):
		from dinext_common.infosec import recorder

		with (
			tempfile.TemporaryDirectory() as directory,
			_patch_local("conf", frappe._dict(information_security_spool_path=directory)),
			_patch_local("site", "current.example.invalid"),
			patch.object(recorder, "_write_independently") as recovered,
		):
			event = recorder.make_event("object.access", "denied", actor="Guest")
			entry = Path(directory) / f"{event.event_id}.json"
			envelope = recorder.packed(event.envelope())
			entry.write_text(envelope, encoding="utf-8")
			self.assertIsNone(recorder.reserve_event(event.event_id))
			self.assertEqual(recorder.replay_reserve(), 0)
			recovered.assert_not_called()
			self.assertEqual(entry.read_text(encoding="utf-8"), envelope)

	def test_reserve_syncs_new_base_and_scoped_directories(self):
		from dinext_common.infosec import recorder

		with (
			tempfile.TemporaryDirectory() as directory,
			_patch_local("conf", frappe._dict(information_security_spool_path=str(Path(directory) / "reserve"))),
			_patch_local("site", "current.example.invalid"),
			patch.object(recorder, "_write_independently", side_effect=OSError),
			patch.object(recorder, "_fsync_directory", wraps=recorder._fsync_directory) as fsync,
		):
			event = recorder.make_event("object.access", "denied", actor="Guest")
			recorder.record_observation(event, force=True)
			path = recorder._spool_path()
			self.assertEqual([call.args[0] for call in fsync.call_args_list], [path, path.parent, path.parent.parent])
			self.assertEqual(recorder.reserve_event(event.event_id), event)

	def test_replay_recovers_a_limited_batch_past_invalid_and_conflicting_entries(self):
		from dinext_common.infosec import recorder

		with (
			tempfile.TemporaryDirectory() as directory,
			patch.object(recorder, "_spool_path", return_value=Path(directory)),
			patch.object(frappe, "logger") as logger,
		):
			original = recorder.make_event("object.access", "denied", actor="Guest")
			conflict, first, second = [replace(original, event_id=digit * 32) for digit in "345"]
			malformed = Path(directory) / f"{'1' * 32}.json"
			malformed.write_text("Synthetic invalid payload", encoding="utf-8")
			unreadable = Path(directory) / f"{'2' * 32}.json"
			unreadable.mkdir()
			for event in (conflict, first, second):
				entry = Path(directory) / f"{event.event_id}.json"
				entry.write_text(recorder.packed(event.envelope()), encoding="utf-8")

			accepted = []

			def accept(event):
				if event == conflict:
					raise recorder.AuditConflict("Synthetic conflict detail")
				accepted.append(event)

			with patch.object(recorder, "_write_independently", side_effect=accept):
				self.assertEqual(recorder.replay_reserve(limit=1), 1)
				self.assertEqual(accepted, [first])
				self.assertEqual(recorder.replay_reserve(limit=1), 1)
				self.assertEqual(accepted, [first, second])
			self.assertTrue(malformed.is_file())
			self.assertTrue(unreadable.is_dir())
			self.assertTrue((Path(directory) / f"{conflict.event_id}.json").is_file())
			for value in (directory, "Synthetic invalid payload", "Synthetic conflict detail"):
				self.assertNotIn(value, str(logger.mock_calls))

	def test_replay_syncs_completed_removals_even_when_the_database_disconnects(self):
		from dinext_common.infosec import recorder

		with (
			tempfile.TemporaryDirectory() as directory,
			patch.object(recorder, "_spool_path", return_value=Path(directory)),
			patch.object(recorder, "_write_independently", side_effect=[None, ConnectionError]),
			patch.object(recorder, "_fsync_directory", wraps=recorder._fsync_directory) as sync,
		):
			original = recorder.make_event("object.access", "denied", actor="Guest")
			first, second = [replace(original, event_id=digit * 32) for digit in "12"]
			for event in (first, second):
				entry = Path(directory) / f"{event.event_id}.json"
				entry.write_text(recorder.packed(event.envelope()), encoding="utf-8")

			with self.assertRaises(ConnectionError):
				recorder.replay_reserve()
			sync.assert_called_once_with(Path(directory))
			self.assertEqual({entry.stem for entry in Path(directory).glob("*.json")}, {second.event_id})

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

	def test_database_outage_cannot_confirm_unstored_retry_evidence(self):
		from dinext_common.infosec import recorder

		first = recorder.make_event("output.printed", "success", actor="Guest", external_id="reserve-evidence")
		with (
			tempfile.TemporaryDirectory() as directory,
			patch.object(recorder, "_spool_path", return_value=Path(directory) / "audit"),
			patch.object(recorder, "_write_independently", side_effect=ConnectionError),
		):
			self.assertEqual(recorder.record_observation(first, force=True), first.event_id)
			reserve = recorder._spool_path() / f"{first.event_id}.json"
			original = reserve.read_bytes()
			for identity in ("a" * 64, "a" * 64, "b" * 64):
				with self.subTest(identity=identity):
					retry = replace(first, context=first.context | {"target_id": identity})
					with self.assertRaises(recorder.AuditUnavailable) as unavailable:
						recorder.record_observation(retry, force=True)
					self.assertEqual(unavailable.exception.http_status_code, 503)
					self.assertEqual(reserve.read_bytes(), original)
			self.assertEqual(recorder.record_observation(first, force=True), first.event_id)

	def test_atomic_reserve_race_cannot_confirm_evidence_absent_from_the_winning_file(self):
		from dinext_common.infosec import recorder

		first = recorder.make_event("output.printed", "success", actor="Guest", external_id="reserve-evidence-race")
		enriched = replace(first, context=first.context | {"target_id": "a" * 64})
		conflict = replace(first, context=first.context | {"target_id": "b" * 64})
		for winner, contender, error in (
			(first, enriched, recorder.AuditUnavailable),
			(enriched, enriched, None),
			(enriched, first, None),
			(enriched, conflict, recorder.AuditConflict),
		):
			with (
				self.subTest(winner=winner.context, contender=contender.context),
				tempfile.TemporaryDirectory() as directory,
				patch.object(recorder, "_spool_path", return_value=Path(directory) / "audit"),
				patch.object(recorder, "_write_independently", side_effect=ConnectionError),
			):
				winning_bytes = recorder.packed(winner.envelope()).encode()

				def create_competing_file(staged, destination):
					with destination.open("xb") as existing:
						existing.write(winning_bytes)
					raise FileExistsError

				with patch.object(recorder.os, "link", side_effect=create_competing_file):
					if error:
						with self.assertRaises(error):
							recorder.record_observation(contender, force=True)
					else:
						self.assertEqual(recorder.record_observation(contender, force=True), winner.event_id)
				reserve = recorder._spool_path() / f"{winner.event_id}.json"
				self.assertEqual(reserve.read_bytes(), winning_bytes)
				self.assertEqual(list(reserve.parent.iterdir()), [reserve])

	def test_conflicting_reserve_retry_and_both_paths_unavailable(self):
		from dinext_common.infosec import recorder

		first = recorder.make_event("object.access", "denied", actor="Guest", external_id="observation-2",
			context={"target_id": "a" * 64})
		conflict = replace(first, context=first.context | {"target_id": "b" * 64})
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
	def setUp(self):
		super().setUp()
		if not getattr(frappe.local, "site", None):
			site = _patch_local("site", "lookup.example.invalid")
			site.start()
			self.addCleanup(site.stop)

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
			patch.object(frappe, "db", database),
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
			patch.object(frappe, "db", database),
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
