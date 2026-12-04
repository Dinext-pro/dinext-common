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
	def test_new_envelope_has_context_and_preserves_legacy_fingerprint(self):
		from dinext_common.infosec.events import validate
		from dinext_common.infosec.recorder import make_event

		event = make_event("object.access", "denied", actor="Guest", external_id="synthetic-context",
			response_status=404)
		self.assertEqual(event.envelope()["schema_version"], 2)
		self.assertEqual(event.envelope()["context"]["result_code"], "http_404")
		self.assertEqual(event.envelope()["context"]["http_status"], 404)
		legacy = validate(replace(event, schema_version=1, context=None), replay=True)
		self.assertNotIn("context", legacy.envelope())
		self.assertEqual(event.fingerprint, legacy.fingerprint)
		self.assertEqual(event.fingerprint, replace(event, context=event.context | {"http_status": 403}).fingerprint)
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

	def test_both_envelope_versions_roundtrip_from_reserve(self):
		from dinext_common.infosec import recorder

		with (
			TemporaryDirectory() as directory,
			_patch_local("site", "synthetic.test"),
			_patch_local("session", frappe._dict(user="Guest", sid="Guest")),
			_patch_local("conf", frappe._dict(information_security_spool_path=directory)),
			patch.object(recorder, "_write_independently", side_effect=OSError),
		):
			legacy = replace(recorder.make_event("object.access", "denied"), schema_version=1, context=None)
			event = recorder.make_event("object.access", "denied", response_status=403)
			for entry in (legacy, event):
				recorder.record_observation(entry, force=True)
				self.assertEqual(recorder.reserve_event(entry.event_id).envelope(), entry.envelope())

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

	def test_pending_and_published_context_preserve_mixed_archive_envelopes(self):
		from dinext_common.infosec.recorder import make_event
		from dinext_common.infosec.rotation import _records

		legacy = replace(make_event("object.access", "denied", actor="Guest"), schema_version=1, context=None)
		modern = make_event("object.access", "denied", actor="Guest", response_status=403,
			context={"trace_id": "1" * 32, "gateway_request_id": "SyntheticContext-2"})
		generation = {"name": "synthetic-context-" + modern.event_id, "stream": "application"}
		for event in (legacy, modern):
			self.journal.accept(event)
		filters = {"gateway_request_id": "SyntheticContext-2"}
		self.assertEqual(self.journal.read_page("application", filters)["rows"][0]["context"], modern.context)
		self.assertEqual(self.journal.read_page("application", {"gateway_request_id": "syntheticcontext-2"})["rows"], [])
		with self.assertRaises(frappe.ValidationError):
			self.journal.read_page("application", {"trace_id": "0" * 32})
		for sequence, event in enumerate((legacy, modern), start=1):
			self.journal.publish(event, generation["name"], sequence)
		self.assertEqual(_records(generation), [
			event.envelope() | {"generation": generation["name"], "event_sequence": sequence}
			for sequence, event in enumerate((legacy, modern), start=1)
		])
		self.assertEqual(self.journal.read_page("application", filters)["rows"][0]["context"], modern.context)
		self.assertNotIn("context", self.journal.read_page(
			"application", {"event_id": legacy.event_id},
		)["rows"][0])

	def test_collector_always_sends_the_context_schema(self):
		from contextlib import nullcontext

		from dinext_common.infosec import recorder, rotation

		event = recorder.make_event("object.access", "denied", actor="Guest", response_status=403)
		legacy = replace(recorder.make_event("object.access", "denied", actor="Guest"), schema_version=1, context=None)
		cases = (
			(event, event.envelope()),
			(legacy, legacy.envelope() | {"schema_version": 2, "context": {"result_code": "denied"}}),
		)

		for stored, expected in cases:
			with self.subTest(stored_version=stored.schema_version):
				self.journal.accept(stored)
				frappe.db.set_value(self.journal.INTAKE, stored.event_id, "accepted_at", "1900-01-01 00:00:00")
				received = []

				def acknowledge(payload):
					received.append(payload)
					return {"event_id": payload["event_id"]}

				with (
					patch.object(self.journal, "independent_transaction", side_effect=nullcontext),
					patch.object(rotation.settings, "adapter", return_value=acknowledge),
				):
					self.assertEqual(rotation.collect("synthetic", limit=1), 1)
					self.assertEqual(self.journal.get_event(stored.event_id).envelope(), stored.envelope())
				self.assertEqual(received, [expected])
				self.assertIsNotNone(frappe.db.get_value(self.journal.INTAKE, stored.event_id, "collected_at"))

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
