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
			"schema_version": 2, "context": {**delivery_identity, "http_status": 206},
		}
		payload = {
			"source_id": "synthetic-workstation", "event_id": "print-1", "kind": "output.printed",
			"outcome": "success", "occurred_at": "2026-12-03T08:31:00+00:00", "operation_id": "delivery-1",
			"actor": "untrusted@example.invalid", "target_type": "User", "target_name": "untrusted",
			"details": {"device": "synthetic-printer"},
		}
		source = SimpleNamespace(source_id="synthetic-workstation", allowed_kinds="output.printed", workstation_id=None)
		with (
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

			delivery["schema_version"] = 1
			delivery.pop("context")
			external_events.ingest_external_event(payload)
			legacy = record.call_args.args[0]
			self.assertEqual(legacy.context["subject_type"], "unknown")
			self.assertNotIn("subject_id", legacy.context)
			self.assertNotIn("target_id", legacy.context)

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
