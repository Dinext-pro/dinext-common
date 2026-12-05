from dataclasses import replace
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import frappe
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from dinext_common.tests.test_infosec_journal import AuditTestCase, _patch_local


class TestInvestigationContext(AuditTestCase):
	def test_current_envelope_requires_the_numeric_schema_and_valid_context(self):
		from dinext_common.infosec.events import validate
		from dinext_common.infosec.recorder import make_event

		event = make_event("object.access", "denied", actor="Guest", response_status=404)
		self.assertEqual(event.envelope()["schema_version"], 2)
		self.assertEqual(event.envelope()["context"]["result_code"], "http_404")
		self.assertEqual(event.envelope()["context"]["http_status"], 404)
		for version, context in ((1, None), ("2", event.context), (2.0, event.context), (2, None), (2, {})):
			with self.subTest(version=version, context=context), self.assertRaises(frappe.ValidationError):
				validate(replace(event, schema_version=version, context=context), replay=True)

	def test_retry_fingerprint_ignores_transport_but_compares_logical_identity(self):
		from dinext_common.infosec.events import AuditConflict, retry_evidence
		from dinext_common.infosec.recorder import make_event

		event = make_event("object.access", "denied", actor="Guest", external_id="synthetic-context",
			response_status=404, context={"target_id": "a" * 64})
		retry = replace(event, context=event.context | {
			"http_status": 403, "result_code": "http_403", "trace_id": "b" * 32,
		})
		different = replace(event, context=event.context | {"target_id": "c" * 64})
		self.assertEqual(event.fingerprint, retry.fingerprint)
		self.assertEqual(event.event_id, different.event_id)
		self.assertEqual(event.fingerprint, different.fingerprint)
		with self.assertRaises(AuditConflict):
			retry_evidence(different, event.fingerprint, event.retry_identity)
		self.assertNotEqual(event.fingerprint, replace(event, outcome="success").fingerprint)

	def test_context_rejects_unregistered_fields_and_unbounded_types(self):
		from dinext_common.infosec.events import validate
		from dinext_common.infosec.recorder import make_event

		event = make_event("object.access", "success", actor="Guest")
		for context in (
			{"raw_headers": {}},
			{"http_status": True},
			{"trace_id": "0" * 32},
			{"route": "/api/resource/Synthetic?secret=example"},
			{"export": {"format": "XLSX", "row_count": -1}},
			{"export": {"format": "CSV", "filters": {"value": "synthetic"}}},
		):
			with self.subTest(context=context), self.assertRaises(frappe.ValidationError):
				validate(replace(event, context={"result_code": "success", **context}), replay=True)

	def test_reserve_roundtrips_current_envelope_and_leaves_invalid_records(self):
		from dinext_common.infosec import recorder

		with (
			TemporaryDirectory() as directory,
			_patch_local("site", "synthetic.test"),
			_patch_local("session", frappe._dict(user="Guest", sid="Guest")),
			_patch_local("conf", frappe._dict(information_security_spool_path=directory)),
			patch.object(recorder, "_write_independently", side_effect=OSError),
		):
			event = recorder.make_event("object.access", "denied", response_status=403)
			recorder.record_observation(event, force=True)
			self.assertEqual(recorder.reserve_event(event.event_id).envelope(), event.envelope())
			invalid = (
				{"schema_version": 1},
				{"schema_version": "2"},
				{"context": None},
				{"context": {"result_code": "denied", "raw_headers": {}}},
				{"site": "foreign.test"},
				{"occurrence_supplied": "true"},
			)
			paths = []
			for fields in invalid:
				envelope = event.envelope() | fields | {"event_id": uuid4().hex}
				if fields == {"schema_version": 1}:
					del envelope["context"]
				path = recorder._spool_path() / (envelope["event_id"] + ".json")
				path.write_text(recorder.packed(envelope), encoding="utf-8")
				paths.append(path)
			with (
				patch.object(recorder, "_write_independently") as recovered,
				patch.object(frappe, "logger") as logger,
			):
				self.assertEqual(recorder.replay_reserve(), 1)
				recovered.assert_called_once_with(event)
				self.assertEqual(logger.return_value.error.call_count, len(invalid))
			self.assertTrue(all(path.exists() for path in paths))

	def test_storage_refuses_invalid_schema_or_context_before_inserting(self):
		from dinext_common.infosec import journal, recorder

		event = recorder.make_event("object.access", "success", actor="Guest")
		for invalid in (replace(event, schema_version=1, context=None), replace(event, context=None)):
			with self.subTest(invalid=invalid), patch.object(journal, "insert_row") as insert:
				with self.assertRaises(frappe.ValidationError):
					journal.accept(invalid)
				insert.assert_not_called()
				with self.assertRaises(frappe.ValidationError):
					journal.publish(invalid, "synthetic", 1)
				insert.assert_not_called()

	def test_storage_refuses_invalid_schema_or_context_when_reading(self):
		from dinext_common.infosec import journal, recorder

		event = recorder.make_event("object.access", "success", actor="Guest")
		row = journal._event_values(event)
		for fields in (
			{"schema_version": 1}, {"schema_version": 2.0}, {"investigation_context": None},
			{"actor": " actor"}, {"occurred_at": None}, {"details": '{"operation":" read "}'},
			{"details": '{"operation": "read"}'}, {"details": '{"operation":"read","operation":"write"}'},
		):
			with self.subTest(fields=fields):
				with self.assertRaises(frappe.ValidationError):
					journal._row_event(row | fields | {"name": event.event_id}, event.stream)

	def test_trusted_proxy_uses_the_nearest_untrusted_hop_and_safe_route(self):
		from dinext_common.infosec.request_context import request_metadata

		trace = "1" * 32
		env = EnvironBuilder(
			path="/api/resource/Synthetic/secret?token=synthetic", method="GET",
			headers={"X-Forwarded-For": "192.0.2.19, 198.51.100.20, 10.0.0.2",
				"X-Request-ID": "gateway-1", "traceparent": f"00-{trace}-{'2' * 16}-01"},
			environ_overrides={"REMOTE_ADDR": "10.0.0.3"},
		).get_environ()
		with _patch_local("conf", frappe._dict(information_security_trusted_proxy_cidrs=["10.0.0.0/24"],
				information_security_destination_ip="2001:db8::1")):
			result = request_metadata(Request(env))
		self.assertEqual(result["client_ip"], "198.51.100.20")
		self.assertEqual(result["peer_ip"], "10.0.0.3")
		self.assertEqual(result["destination_ip"], "2001:db8::1")
		self.assertEqual(result["trace_id"], trace)
		self.assertEqual(result["gateway_request_id"], "gateway-1")
		self.assertEqual(result["route"], "/api/resource/{doctype}/{name}")
		self.assertNotIn("synthetic", str(result))

	def test_v2_route_uses_native_template_without_path_arguments(self):
		from dinext_common.infosec.request_context import request_metadata

		request = Request(EnvironBuilder(
			path="/api/v2/document/Synthetic/invoice-1/method/submit?secret=synthetic", method="POST",
		).get_environ())
		self.assertEqual(request_metadata(request)["route"], "/api/v2/document/{doctype}/{name}/method/{method}")

	def test_headers_from_untrusted_peer_and_malformed_chains(self):
		from dinext_common.infosec.request_context import request_metadata

		for peer, chain, cidrs in (
			("192.0.2.10", "198.51.100.1", ["10.0.0.0/24"]),
			("10.0.0.1", "198.51.100.1, invalid", ["10.0.0.0/24"]),
			("10.0.0.1", "198.51.100.1", ["invalid"]),
			("10.0.0.1", "198.51.100.1", ["0.0.0.0/0"]),
		):
			request = Request(EnvironBuilder(
				headers={"X-Forwarded-For": chain, "X-Request-ID": "client, false",
					"traceparent": "00-" + "0" * 32 + "-" + "2" * 16 + "-00"},
				environ_overrides={"REMOTE_ADDR": peer},
			).get_environ())
			with self.subTest(peer=peer, chain=chain, cidrs=cidrs), _patch_local(
				"conf", frappe._dict(information_security_trusted_proxy_cidrs=cidrs),
			):
				result = request_metadata(request)
				self.assertEqual(result["client_ip"], peer)
				self.assertNotIn("gateway_request_id", result)
				self.assertNotIn("trace_id", result)

	def test_authentication_is_observed_from_native_session_changes(self):
		from dinext_common.infosec.request_context import authentication_method, observe_authentication

		session = frappe._dict(user="auditor@example.invalid", sid="native", data=frappe._dict())
		with (
			_patch_local("session", session),
			_patch_local("session_obj", frappe._dict(sid="native", data=session)),
			_patch_local("infosec_verified_auth", None),
		):
			observe_authentication(lambda: None, "oauth2")()
			self.assertEqual(authentication_method(), "session_cookie")

			def verified():
				session.data = frappe._dict()
				session.sid = session.user

			observe_authentication(verified, "api_key")()
			self.assertEqual(authentication_method(), "api_key")
			session.data = frappe._dict()
			self.assertIsNone(authentication_method())

	def test_native_credential_denial_records_actual_http_status_once(self):
		from dinext_common.infosec import auth_events

		request = Request(EnvironBuilder(path="/api/method/login", method="POST").get_environ())
		with (
			_patch_local("request", request),
			_patch_local("form_dict", frappe._dict(usr="synthetic@example.invalid")),
			_patch_local("infosec_login_final", False),
			_patch_local("infosec_failed_login", None),
			patch.object(auth_events, "is_enabled", return_value=True),
			patch.object(auth_events, "record_observation") as record,
		):
			auth_events.activity_log_inserted(SimpleNamespace(operation="Login", status="Failed", user="Guest"))
			auth_events.after_request(request, SimpleNamespace(status_code=401))
		record.assert_called_once()
		event = record.call_args.args[0]
		self.assertEqual(event.details["login"], "synthetic@example.invalid")
		self.assertEqual(event.context["result_code"], "credentials_denied")
		self.assertEqual(event.context["http_status"], 401)


class TestInvestigationStorage(AuditTestCase):
	def setUp(self):
		super().setUp()
		if not getattr(frappe.local, "site", None):
			self.skipTest("Requires the Frappe site")
		from dinext_common.infosec import journal

		self.journal = journal
		frappe.db.savepoint("synthetic_context")
		self.addCleanup(frappe.db.rollback, save_point="synthetic_context")

	def test_native_impersonation_captures_both_accounts_before_session_marker_is_written(self):
		from frappe.auth import LoginManager

		from dinext_common.infosec import auth_events, request_context

		account = frappe.get_doc({
			"doctype": "User", "email": f"ctx-{uuid4().hex}@example.invalid",
			"first_name": "Synthetic Context", "send_welcome_email": 0,
		}).insert(ignore_permissions=True)
		old_session = frappe._dict(user="Administrator", data=frappe._dict(session_end=None, audit_user=None))
		session_obj = SimpleNamespace(data=old_session, set_impersonated=Mock())
		events = []

		def login_as(user, **options):
			self.assertEqual(user, account.name)
			self.assertFalse(session_obj.set_impersonated.called)
			for outcome in ("pending", "success"):
				events.append(auth_events._login_event(user, outcome))

		with (
			_patch_local("request", None),
			_patch_local("session", old_session),
			_patch_local("session_obj", session_obj),
		):
			native_switch = request_context._impersonation(LoginManager.impersonate)
			native_switch(SimpleNamespace(login_as=login_as), account.name)
		session_obj.set_impersonated.assert_called_once_with("Administrator")
		for event in events:
			context = event.context
			self.assertEqual(context["subject_id"], context["effective_user_id"])
			self.assertEqual(context["target_id"], context["effective_user_id"])
			self.assertNotEqual(context["initiator_id"], context["effective_user_id"])

	def test_pending_and_published_context_match_the_archived_envelope_in_both_journals(self):
		from dinext_common.infosec import recorder
		from dinext_common.infosec.rotation import _records

		for kind in ("object.access", "identity.user"):
			event = recorder.make_event(kind, "denied", actor="Guest", response_status=404,
				context={"gateway_request_id": "SyntheticCase", "trace_id": "a" * 32})
			with self.subTest(stream=event.stream):
				generation = self.journal.generation_state(event.stream)
				self.journal.accept(event)

				filters = {"gateway_request_id": "SyntheticCase", "event_id": event.event_id}
				self.assertEqual(self.journal.read_page(event.stream, filters)["rows"][0]["context"], event.context)
				self.assertEqual(self.journal.read_page(event.stream, filters | {"gateway_request_id": "syntheticcase"})["rows"], [])
				with self.assertRaises(frappe.ValidationError):
					self.journal.read_page(event.stream, {"trace_id": "0" * 32})

				sequence = generation["event_count"] + 1
				self.journal.publish(event, generation["name"], sequence)
				archived = next(record for record in _records(generation) if record["event_id"] == event.event_id)
				self.assertEqual(archived, event.envelope() | {
					"generation": generation["name"], "event_sequence": sequence,
				})
				row = self.journal.read_page(event.stream, filters)["rows"][0]
				self.assertEqual(row["schema_version"], 2)
				self.assertEqual(row["context"], event.context)

	def test_corrupt_pending_head_does_not_block_publication_or_collection(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder, rotation

		journal = self.journal
		for stage in ("drain", "collect"):
			with self.subTest(stage=stage):
				bad = [
					recorder.make_event("object.access", "denied", actor="Guest"),
					recorder.make_event("object.access", "denied", actor="Guest"),
				]
				good = recorder.make_event("object.access", "denied", actor="Guest")
				sentinel = recorder.make_event("object.access", "success", actor="Guest")
				for index, event in enumerate([*bad, good, sentinel]):
					journal.accept(event)
					frappe.db.set_value(journal.INTAKE, event.event_id, "accepted_at", f"1700-01-01 00:00:0{index}")
				damage = ({"investigation_context": '{"result_code":"denied","payload":"private"}'},
					{"details": '{"operation":" read "}'})
				for event, fields in zip(bad, damage, strict=True):
					frappe.db.set_value(journal.INTAKE, event.event_id, dict(fields), update_modified=False)

				if stage == "drain":
					generation = journal.generation_state("application")
					self.assertEqual(journal.drain("application", limit=1), 0)
					self.assertEqual(journal.generation_state("application")["event_count"], generation["event_count"])
					self.assertEqual(journal.drain("application", limit=1), 1)
					self.assertEqual(
						journal.generation_state("application")["event_count"], generation["event_count"] + 1,
					)
					self.assertEqual(frappe.db.get_value(journal.INTAKE, good.event_id, "status"), "Published")
					frappe.db.set_value(journal.INTAKE, good.event_id, "collected_at", "1700-01-02")
				else:
					receiver = Mock(side_effect=lambda envelope: {"event_id": envelope["event_id"]})
					with (
						patch.object(journal, "independent_transaction", side_effect=nullcontext),
						patch.object(rotation.settings, "adapter", return_value=receiver),
					):
						self.assertEqual(rotation.collect("synthetic", limit=1), 0)
						receiver.assert_not_called()
						self.assertEqual(rotation.collect("synthetic", limit=1), 1)
					receiver.assert_called_once_with(good.envelope())
					self.assertIsNotNone(frappe.db.get_value(journal.INTAKE, good.event_id, "collected_at"))

				sentinel_state = frappe.db.get_value(journal.INTAKE, sentinel.event_id,
					["status", "collected_at"], as_dict=True)
				self.assertEqual(dict(sentinel_state), {"status": "Pending", "collected_at": None})
				for event, fields in zip(bad, damage, strict=True):
					row = frappe.db.get_value(journal.INTAKE, event.event_id,
						["status", "collected_at", *fields], as_dict=True)
					self.assertEqual(dict(row), {"status": "Quarantined", "collected_at": None, **fields})

	def test_corrupt_published_row_preserves_archive_and_query_pagination(self):
		from contextlib import nullcontext

		from dinext_common.infosec import management, recorder, rotation
		from dinext_common.infosec.events import AuditUnavailable

		journal = self.journal
		generation = journal.generation_state("application")
		events = [
			recorder.make_event("object.access", "denied", actor="Guest",
				target_name="Synthetic archive damage", occurred_at=f"1700-01-01T00:00:0{index}+00:00")
			for index in range(3)
		]
		for sequence, event in enumerate(events, start=generation["event_count"] + 1):
			journal.accept(event)
			journal.publish(event, generation["name"], sequence)
		frappe.db.set_value(journal.GENERATION, generation["name"], "event_count", generation["event_count"] + len(events))
		rotation.seal_generation("application", "Guest", "Test corruption", "synthetic")
		bad = events[1]
		doctype = journal.JOURNALS["application"]
		frappe.db.set_value(doctype, bad.event_id, "actor", " leading-space")
		with (
			patch.object(journal, "independent_transaction", side_effect=nullcontext),
			patch.object(rotation.settings, "adapter") as archive,
		):
			self.assertFalse(rotation._archive("application"))
			archive.assert_not_called()
			current = journal.generation_state("application")
			self.assertEqual(current["status"], "Sealed")
			self.assertEqual(current["event_count"], generation["event_count"] + len(events))
			self.assertIsNone(current["archive_receipt"])
			self.assertEqual(rotation.status("application")["status"], "archive_corrupt_record")
			with self.assertRaises(AuditUnavailable):
				journal.get_event(bad.event_id)

		filters = {"target_name": "Synthetic archive damage", "limit": 1}
		first = journal.read_page("application", filters)
		middle = journal.read_page("application", filters, first["next_cursor"])
		last = journal.read_page("application", filters, middle["next_cursor"])
		self.assertEqual([row["event_id"] for row in first["rows"] + last["rows"]], [events[2].event_id, events[0].event_id])
		self.assertEqual((middle["rows"], middle["skipped_invalid"]), ([], 1))
		self.assertIsNone(last["next_cursor"])
		with patch.object(management, "authorize"), patch.object(management, "record_observation") as record:
			with self.assertRaises(AuditUnavailable):
				management.export_audit_events("application", filters, first["next_cursor"])
			self.assertEqual(record.call_args.args[0].outcome, "failure")
		self.assertEqual(frappe.db.get_value(doctype, bad.event_id, "actor"), " leading-space")

	def test_collection_acknowledges_valid_rows_across_streams_and_preserves_corrupt_published_rows(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder, rotation

		journal = self.journal
		first = recorder.make_event("object.access", "denied", actor="Guest")
		bad = recorder.make_event("object.access", "denied", actor="Guest")
		last = recorder.make_event("identity.user", "denied", actor="Guest")
		for index, event in enumerate((first, bad, last)):
			journal.accept(event)
			frappe.db.set_value(journal.INTAKE, event.event_id, "accepted_at", f"1700-01-01 00:00:0{index}")

		doctype = journal.JOURNALS[bad.stream]
		journal.publish(bad, "synthetic-damaged-generation", 1)
		frappe.db.set_value(doctype, bad.event_id, "source", "invalid-source")
		receiver = Mock(side_effect=lambda envelope: {"event_id": envelope["event_id"]})
		with (
			patch.object(journal, "independent_transaction", side_effect=nullcontext),
			patch.object(rotation.settings, "adapter", return_value=receiver),
		):
			self.assertEqual(rotation.collect("synthetic", limit=2), 2)
		self.assertEqual([call.args[0] for call in receiver.call_args_list], [first.envelope(), last.envelope()])
		for event in (first, last):
			self.assertIsNotNone(frappe.db.get_value(journal.INTAKE, event.event_id, "collected_at"))
		row = frappe.db.get_value(journal.INTAKE, bad.event_id, ["status", "collected_at"], as_dict=True)
		self.assertEqual(dict(row), {"status": "Quarantined", "collected_at": None})
		self.assertEqual(frappe.db.get_value(doctype, bad.event_id, "source"), "invalid-source")

	def test_normal_collection_and_publication_use_one_bounded_batch(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder

		journal = self.journal
		events = [recorder.make_event("object.access", "denied", actor="Guest") for _index in range(3)]
		for index, event in enumerate(events):
			journal.accept(event)
			frappe.db.set_value(journal.INTAKE, event.event_id, "accepted_at", f"1700-01-01 00:00:0{index}")
		with (
			patch.object(journal, "independent_transaction", side_effect=nullcontext),
			patch.object(journal, "_collection_batch", wraps=journal._collection_batch) as select,
		):
			self.assertEqual(journal.pending_collection(1), events[:1])
		select.assert_called_once()
		self.assertEqual(select.call_args.args[0], 1)

		native_query = frappe.db.sql
		locked_limits = []

		def observe_query(query, *args, **kwargs):
			text = str(query).lower()
			if text.startswith("select") and "accepted_at" in text and "for update" in text:
				locked_limits.append(text.rsplit("limit ", maxsplit=1)[-1].split()[0])
			return native_query(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", side_effect=observe_query):
			self.assertEqual(journal.drain("application", limit=1), 1)
		self.assertEqual(locked_limits, ["1"])

	def test_storage_fault_does_not_quarantine_a_valid_event(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder

		journal = self.journal
		event = recorder.make_event("object.access", "denied", actor="Guest")
		journal.accept(event)
		frappe.db.set_value(journal.INTAKE, event.event_id, "accepted_at", "1700-01-01")
		with (
			patch.object(journal, "independent_transaction", side_effect=nullcontext),
			patch.object(journal, "_row_event", side_effect=ConnectionError),
		):
			with self.assertRaises(ConnectionError):
				journal.drain("application", limit=1)
			with self.assertRaises(ConnectionError):
				journal.pending_collection(1)
		self.assertEqual(frappe.db.get_value(journal.INTAKE, event.event_id, "status"), "Pending")

	def test_retry_identity_survives_reserve_replay_publication_and_retention(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder
		from dinext_common.infosec.events import AuditConflict

		journal = self.journal
		with (
			TemporaryDirectory() as directory,
			_patch_local("conf", frappe._dict(frappe.conf, information_security_spool_path=directory)),
		):
			first = recorder.make_event("output.printed", "success", actor="Guest", external_id=uuid4().hex,
				context={"target_id": "a" * 64})
			partial = replace(first, context={key: value for key, value in first.context.items() if key != "target_id"})
			other = replace(first, context=first.context | {"target_id": "b" * 64})
			with patch.object(recorder, "_write_independently", side_effect=ConnectionError):
				self.assertEqual(recorder.record_observation(first, force=True), first.event_id)
				self.assertEqual(recorder.record_observation(partial, force=True), first.event_id)
				with self.assertRaises(AuditConflict):
					recorder.record_observation(other, force=True)
			with patch.object(journal, "independent_transaction", side_effect=nullcontext):
				self.assertEqual(recorder.replay_reserve(), 1)
				self.assertIsNone(recorder.reserve_event(first.event_id))
				self.assertEqual(journal.get_event(first.event_id), first)
				with self.assertRaises(AuditConflict):
					journal.accept(other)

				journal.publish(first, "synthetic-retry-generation", 1)
				self.assertEqual(journal.accept(partial), first.event_id)
				self.assertEqual(journal.get_event(first.event_id), first)
				with self.assertRaises(AuditConflict):
					journal.accept(other)

				frappe.db.delete(journal.JOURNALS[first.stream], {"name": first.event_id})
				frappe.db.set_value(journal.INTAKE, first.event_id, "status", "Expired")
				self.assertEqual(journal.accept(partial), first.event_id)
				with self.assertRaises(AuditConflict):
					journal.accept(other)

	def test_retry_can_add_known_identity_evidence_without_rewriting_original(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder
		from dinext_common.infosec.events import AuditConflict

		journal = self.journal
		original = recorder.make_event("output.printed", "success", actor="Guest", external_id=uuid4().hex)
		enriched = replace(original, context=original.context | {"target_id": "a" * 64})
		conflict = replace(original, context=original.context | {"target_id": "b" * 64})
		with (
			TemporaryDirectory() as directory,
			_patch_local("conf", frappe._dict(frappe.conf, information_security_spool_path=directory)),
			patch.object(journal, "independent_transaction", side_effect=nullcontext),
		):
			with patch.object(recorder, "_write_independently", side_effect=ConnectionError):
				self.assertEqual(recorder.record_observation(original, force=True), original.event_id)
			self.assertEqual(recorder.record_observation(enriched, force=True), original.event_id)
			self.assertEqual(journal.get_event(original.event_id), original)
			with self.assertRaises(AuditConflict):
				journal.accept(conflict)

	def test_collector_sends_the_current_envelope_with_original_identifier(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder, rotation

		event = recorder.make_event("object.access", "denied", actor="Guest", response_status=403)
		self.journal.accept(event)
		frappe.db.set_value(self.journal.INTAKE, event.event_id, "accepted_at", "1900-01-01 00:00:00")
		received = []

		def acknowledge(payload):
			received.append(payload)
			return {"event_id": payload["event_id"]}

		with (
			patch.object(self.journal, "independent_transaction", side_effect=nullcontext),
			patch.object(rotation.settings, "adapter", return_value=acknowledge),
		):
			self.assertEqual(rotation.collect("synthetic", limit=1), 1)
			self.assertEqual(self.journal.get_event(event.event_id).envelope(), event.envelope())
		self.assertEqual(received, [event.envelope()])
		self.assertIsNotNone(frappe.db.get_value(self.journal.INTAKE, event.event_id, "collected_at"))

	def test_collector_reads_both_statuses_in_order_and_commits_only_matching_receipts(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder, rotation

		events = [recorder.make_event("object.access", "denied", actor="Guest") for _ in range(4)]
		for index, event in enumerate(events):
			self.journal.accept(event)
			frappe.db.set_value(self.journal.INTAKE, event.event_id, "accepted_at", f"1800-01-01 00:00:0{index}")
		self.journal.publish(events[1], "synthetic-collector-generation", 1)
		frappe.db.set_value(self.journal.INTAKE, events[0].event_id, "status", "Expired")
		attempts = []

		def acknowledge(payload):
			attempts.append(payload["event_id"])
			return {"event_id": events[1].event_id}

		with (
			patch.object(self.journal, "independent_transaction", side_effect=nullcontext) as transaction,
			patch.object(rotation.settings, "adapter", return_value=acknowledge),
		):
			self.assertEqual(rotation.collect("synthetic", limit=3), 1)

		self.assertEqual(attempts, [events[1].event_id, events[2].event_id])
		self.assertEqual(transaction.call_count, 2)
		self.assertIsNotNone(frappe.db.get_value(self.journal.INTAKE, events[1].event_id, "collected_at"))
		for event in (events[0], *events[2:]):
			self.assertIsNone(frappe.db.get_value(self.journal.INTAKE, event.event_id, "collected_at"))

	def test_collector_stops_starting_deliveries_after_the_time_budget(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder, rotation

		events = [recorder.make_event("object.access", "denied", actor="Guest") for _ in range(2)]
		for index, event in enumerate(events):
			self.journal.accept(event)
			frappe.db.set_value(self.journal.INTAKE, event.event_id, "accepted_at", f"1800-01-01 00:00:0{index}")

		with (
			patch.object(rotation, "monotonic", side_effect=[0, 1, 6], create=True),
			patch.object(self.journal, "independent_transaction", side_effect=nullcontext),
			patch.object(rotation.settings, "adapter", return_value=lambda payload: {"event_id": payload["event_id"]}),
		):
			self.assertEqual(rotation.collect("synthetic", limit=2), 1)

		self.assertIsNotNone(frappe.db.get_value(self.journal.INTAKE, events[0].event_id, "collected_at"))
		self.assertIsNone(frappe.db.get_value(self.journal.INTAKE, events[1].event_id, "collected_at"))

	def test_collector_sends_an_event_once_when_its_status_changes_between_reads(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder, rotation

		event = recorder.make_event("object.access", "denied", actor="Guest")
		self.journal.accept(event)
		frappe.db.set_value(self.journal.INTAKE, event.event_id, "accepted_at", "1800-01-01 00:00:00")
		native_query = frappe.db.sql
		published = False

		def publish_between_reads(query, *args, **kwargs):
			nonlocal published
			rows = native_query(query, *args, **kwargs)
			text = str(query).lower()
			if text.startswith("select") and "accepted_at" in text and "collected_at" in text:
				rows = [row for row in rows if row.name == event.event_id]
				if not published:
					published = True
					self.journal.publish(event, "synthetic-collector-generation", 1)
			return rows

		receiver = Mock(side_effect=lambda payload: {"event_id": payload["event_id"]})
		with (
			patch.object(self.journal, "independent_transaction", side_effect=nullcontext),
			patch.object(frappe.db, "sql", side_effect=publish_between_reads),
			patch.object(rotation.settings, "adapter", return_value=receiver),
		):
			self.assertEqual(rotation.collect("synthetic", limit=2), 1)

		self.assertTrue(published)
		receiver.assert_called_once_with(event.envelope())
