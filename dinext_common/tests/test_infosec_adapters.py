# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch


class TestStandardAuditAdapters(TestCase):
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
