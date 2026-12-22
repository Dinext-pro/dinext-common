# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe


class TestStandardAuditAdapters(TestCase):
	def test_authorized_external_event_preserves_retryable_storage_error(self):
		from dinext_common.infosec import external_events
		from dinext_common.infosec.recorder import AuditUnavailable

		payload = {
			"source_id": "synthetic-provider", "event_id": "health-1", "kind": "source.health",
			"outcome": "success", "occurred_at": "2026-12-03T08:30:00+00:00",
		}
		source = SimpleNamespace(source_id="synthetic-provider", allowed_kinds="source.health", workstation_id=None)
		with (
			patch.object(frappe.local, "session", frappe._dict(user="source@example.invalid"), create=not hasattr(frappe.local, "session")),
			patch.object(frappe.local, "flags", frappe._dict(in_test=True), create=not hasattr(frappe.local, "flags")),
			patch.object(external_events, "get_external_source", return_value=source),
			patch.object(external_events, "record_observation", side_effect=AuditUnavailable) as record,
		):
			with self.assertRaises(AuditUnavailable) as error:
				external_events.ingest_external_event(payload)
		self.assertEqual(error.exception.http_status_code, 503)
		self.assertTrue(record.call_args.kwargs["force"])
		self.assertNotIn("subject_id", record.call_args.args[0].context)

	def test_physical_confirmation_inherits_only_stored_delivery_identity(self):
		from dinext_common.infosec import external_events

		delivery_identity = {
			"subject_type": "user",
			"subject_id": "af721931-f387-4d2d-b1ff-80e72af55a57",
			"effective_user_id": "af721931-f387-4d2d-b1ff-80e72af55a57",
			"initiator_id": "20a381d1-6c76-4e5a-8512-4d576a8cce81",
			"target_kind": "document",
			"target_id": "ff712a29-d754-4c96-a5a1-ba1d87348f4f",
		}
		delivery = {
			"kind": "output.delivered", "outcome": "success", "actor": "original@example.invalid",
			"target_type": "Issue", "target_name": "CASE-1", "session_id": "original-session",
			"schema_version": 2, "context": {**delivery_identity, "http_status": 206, "result_code": "success"},
		}
		payload = {
			"source_id": "synthetic-workstation", "event_id": "print-1", "kind": "output.printed",
			"outcome": "success", "occurred_at": "2026-12-03T08:31:00+00:00", "operation_id": "delivery-1",
			"actor": "untrusted@example.invalid", "target_type": "User", "target_name": "untrusted",
			"details": {"device": "synthetic-printer"},
		}
		source = SimpleNamespace(source_id="synthetic-workstation", allowed_kinds="output.printed", workstation_id=None)
		with (
			patch("frappe.translate.get_all_translations", return_value={}),
			patch.object(frappe.local, "session", frappe._dict(user="reporter@example.invalid"), create=not hasattr(frappe.local, "session")),
			patch.object(frappe.local, "flags", frappe._dict(in_test=True), create=not hasattr(frappe.local, "flags")),
			patch.object(external_events, "get_external_source", return_value=source),
			patch.object(external_events, "get_event", return_value=SimpleNamespace(envelope=lambda: delivery)),
			patch.object(external_events, "record_observation") as record,
		):
			external_events.ingest_external_event(payload)
			event = record.call_args.args[0]
			self.assertEqual((event.actor, event.target_name), ("original@example.invalid", "CASE-1"))
			self.assertEqual({key: event.context.get(key) for key in delivery_identity}, delivery_identity)
			self.assertIsNone(event.context.get("http_status"))

			for invalid in (
				{"schema_version": 1}, {"schema_version": "2"}, {"context": None},
				{"context": {"raw_headers": {}, "result_code": "success"}},
			):
				with self.subTest(invalid=invalid):
					record.reset_mock()
					with patch.object(external_events, "get_event", return_value=SimpleNamespace(
						envelope=lambda: delivery | invalid,
					)), self.assertRaises(frappe.ValidationError):
						external_events.ingest_external_event(payload)
					record.assert_not_called()

	def test_signed_ingest_requires_durable_evidence_and_keeps_the_first_envelope(self):
		from contextlib import ExitStack, nullcontext

		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		from frappe.handler import execute_cmd

		from dinext_common.infosec import external_events, identity, journal, recorder
		from dinext_common.tests.test_infosec_journal import _patch_local

		method = "dinext_common.infosec.external_events.ingest_external_event"
		request = Request(EnvironBuilder(method="POST", path=f"/api/method/{method}").get_environ())

		source = SimpleNamespace(source_id="synthetic-provider", allowed_kinds="source.health", workstation_id=None)
		payload = {
			"source_id": "synthetic-provider", "event_id": "health-1", "kind": "source.health",
			"outcome": "success", "occurred_at": "2026-12-03T08:30:00+00:00", "actor": "synthetic-monitor",
		}
		absent = object()
		active_context = {
			field: getattr(frappe.local, field, absent)
			for field in ("flags", "db", "request", "form_dict", "site", "session", "conf")
		}
		for initial, retry in ((None, "a" * 64), ("a" * 64, None)):
			with (
				self.subTest(initial=initial),
				tempfile.TemporaryDirectory() as directory,
				ExitStack() as local_patches,
				patch.object(frappe, "override_whitelisted_method", side_effect=lambda command: command),
				patch.object(frappe, "get_installed_apps", return_value=["dinext_common"]),
				patch("frappe.handler.get_server_script_map", return_value={}),
				patch("frappe.translate.get_all_translations", return_value={}),
				patch.object(external_events, "get_external_source", return_value=source),
				patch.object(identity, "_registry_installed", return_value=True),
				patch.object(identity, "savepoint", side_effect=nullcontext),
				patch.object(journal, "independent_transaction", side_effect=nullcontext),
				patch.object(identity, "_document_id", side_effect=[initial or ConnectionError, retry or ConnectionError]),
				patch.object(recorder, "_write_independently", side_effect=ConnectionError),
			):
				fixture_context = {
					"flags": frappe._dict(in_test=True),
					"db": object(),
					"request": request,
					"form_dict": frappe._dict(payload=payload),
					"site": "synthetic.test",
					"session": frappe._dict(user="source@example.invalid"),
					"conf": frappe._dict(information_security_spool_path=directory, encryption_key="synthetic"),
				}
				for field, value in fixture_context.items():
					local_patches.enter_context(_patch_local(field, value))
				first = execute_cmd(method)["event_id"]
				original = recorder.reserve_event(first)
				if initial:
					self.assertEqual(execute_cmd(method)["event_id"], first)
				else:
					with self.assertRaises(recorder.AuditUnavailable) as unavailable:
						execute_cmd(method)
					self.assertEqual(unavailable.exception.http_status_code, 503)
				self.assertEqual(recorder.reserve_event(first), original)
				self.assertEqual(original.context.get("reporter_id"), initial)
			for field, original_value in active_context.items():
				self.assertTrue(getattr(frappe.local, field, absent) is original_value, f"Changed frappe.local.{field}")


	def test_archive_is_durable_by_identity_and_cannot_be_replaced(self):
		from dinext_common.infosec import adapters, events

		rows = [{"event_id": "001"}, {"event_id": "002"}]
		manifest = {"site": "example.test", "generation": "application-1", "stream": "application",
			"count": len(rows), "digest": events.digest(rows)}
		with tempfile.TemporaryDirectory() as directory:
			with patch.object(adapters, "_site_option", return_value=directory):
				first = adapters.archive_to_directory(manifest, rows)
				second = adapters.archive_to_directory(manifest, rows)
				self.assertEqual(first, second)
				path = Path(directory) / first["receipt"]
				self.assertEqual(len(list(Path(directory).iterdir())), 1)
				self.assertEqual(first["digest"], manifest["digest"])
				path.write_text("broken archive")
				with self.assertRaises((ValueError, OSError)):
					adapters.archive_to_directory(manifest, rows)
				self.assertEqual(path.read_text(), "broken archive")

	def test_collector_uses_https_without_redirect_or_credential_revelation(self):
		from dinext_common.infosec import adapters

		def options(key):
			return {"information_security_collector_url": "https://collector.example.invalid/events",
				"information_security_collector_token": "synthetic-token"}[key]

		event = {"event_id": "abc"}
		response = Mock()
		response.__enter__ = Mock(return_value=response)
		response.__exit__ = Mock(return_value=False)
		response.status_code = 200
		response.raw.read.return_value = b'{"event_id":"abc"}'
		with (
			patch.object(adapters, "_site_option", side_effect=options),
			patch.object(adapters.requests, "post", return_value=response) as post,
		):
			self.assertEqual(adapters.send_to_collector(event), {"event_id": "abc"})
			self.assertFalse(post.call_args.kwargs["allow_redirects"])
			self.assertEqual(post.call_args.kwargs["json"], event)
		with (
			patch.object(adapters, "_site_option", return_value="http://collector.example.invalid/"),
			patch.object(adapters.requests, "post") as post,
		):
			with self.assertRaises(ValueError):
				adapters.send_to_collector(event)
			post.assert_not_called()

	def test_integrity_checks_configured_components_and_detects_change(self):
		import hashlib

		from dinext_common.infosec import adapters

		with tempfile.TemporaryDirectory() as directory:
			file = Path(directory) / "component.txt"
			file.write_bytes(b"original")
			config = {"example": {"path": str(file), "sha256": hashlib.sha256(b"original").hexdigest()}}
			with patch.object(adapters, "_site_option", return_value=config):
				self.assertEqual(adapters.verify_components(("example", "absent")), {"example": True, "absent": False})
				file.write_bytes(b"changed")
				self.assertEqual(adapters.verify_components(("example",)), {"example": False})
