# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from werkzeug.wrappers import Response


def _patch_local(field, value):
	return patch.object(frappe.local, field, value, create=not hasattr(frappe.local, field))


class TestAuditRequest(TestCase):
	def test_scoped_native_entry_points(self):
		from dinext_common.infosec.access_events import request_target

		for path, method, params, expected in (
			("/api/method/frappe.desk.form.load.getdoc", "GET", {"doctype": "Issue", "name": "CASE-1"}, ("DocType", "Issue", "CASE-1", "read")),
			("/api/v1/method/frappe.client.get/Issue", "GET", {"doctype": "Issue", "name": "CASE-1"}, ("DocType", "Issue", "CASE-1", "read")),
			("/api/method/frappe.desk.reportview.get", "POST", {"doctype": "Issue"}, ("DocType", "Issue", None, "list")),
			("/api/method/frappe.desk.reportview.get_list", "POST", {"doctype": "Issue"}, ("DocType", "Issue", None, "list")),
			("/api/method/frappe.client.get_value", "GET", {"doctype": "Issue", "filters": '{"name":"CASE-1"}'}, ("DocType", "Issue", "CASE-1", "read")),
			("/api/method/frappe.desk.query_report.run", "GET", {"report_name": "A Report"}, ("Report", "A Report", None, "read")),
			("/api/method/frappe.desk.desk_page.getpage", "GET", {"name": "A Page"}, ("Page", "A Page", None, "read")),
			("/api/resource/Issue/one/two", "GET", {}, ("DocType", "Issue", "one/two", "read")),
			("/api/v1/resource/Issue", "GET", {}, ("DocType", "Issue", None, "list")),
			("/api/v2/document/Issue/CASE-2/", "PATCH", {}, ("DocType", "Issue", "CASE-2", "write")),
			("/api/v2/document/Issue/CASE-2/method/get_context/", "GET", {}, ("DocType", "Issue", "CASE-2", "read")),
			("/api/v2/method/run_doc_method", "GET", {"document": '{"doctype":"Issue","name":"CASE-2"}'}, ("DocType", "Issue", "CASE-2", "read")),
			("/", "POST", {"cmd": "runserverobj", "dt": "Issue", "dn": "CASE-3"}, ("DocType", "Issue", "CASE-3", "read")),
			("/api/v2/doctype/Issue/count", "GET", {}, ("DocType", "Issue", None, "list")),
			("/", "POST", {"cmd": "frappe.client.get", "doctype": "Issue", "name": "CASE-3"}, ("DocType", "Issue", "CASE-3", "read")),
		):
			with self.subTest(path=path, method=method):
				target = request_target(path, method, params)
				self.assertEqual((target.kind, target.type, target.name, target.operation), expected)

	def test_irrelevant_paths_and_malformed_selectors_are_ignored(self):
		from dinext_common.infosec.access_events import request_target

		self.assertIsNone(request_target("/app/issue/protected", "GET", {}))
		self.assertIsNone(request_target("/api/method/ping", "GET", {}))
		self.assertIsNone(request_target("/api/method/frappe.client.get", "POST", {"doctype": ["Issue"]}))
		self.assertIsNone(request_target("/api/resource/Issue", "OPTIONS", {}))

	def test_outcome_is_taken_from_native_response(self):
		from dinext_common.infosec.access_events import response_outcome

		for code, outcome in ((200, "success"), (403, "denied"), (404, "denied"), (500, "failure")):
			with self.subTest(code=code):
				self.assertEqual(response_outcome(Response(status=code)), outcome)
		self.assertEqual(response_outcome(None), "failure")

	def test_protected_response_has_no_data_when_audit_unavailable(self):
		from dinext_common.infosec import access_events
		from dinext_common.infosec.recorder import AuditUnavailable

		target = access_events.Target("DocType", "Issue", "CASE-1", "read", "desk")
		response = Response("sensitive test value", status=200)
		with (
			patch.object(access_events, "record_observation", side_effect=AuditUnavailable),
			patch.object(access_events, "make_event", return_value=Mock()),
			patch.object(access_events, "_", side_effect=lambda message: message),
		):
			access_events.record_response(target, response)
		self.assertEqual(response.status_code, 503)
		self.assertNotIn(b"sensitive test value", response.get_data())
		self.assertEqual(response.headers["Cache-Control"], "no-store")

	def test_protected_response_fails_closed_on_an_unexpected_audit_error(self):
		from dinext_common.infosec import access_events

		target = access_events.Target("DocType", "Issue", "CASE-1", "read", "desk")
		response = Response("synthetic record", status=200, headers={"Content-Disposition": "attachment"})
		with (
			patch.object(access_events, "record_observation", side_effect=ConnectionError) as record,
			patch.object(access_events, "make_event", return_value=Mock()),
		):
			access_events.record_response(target, response)
		self.assertEqual(response.status_code, 503)
		self.assertNotIn(b"synthetic record", response.get_data())
		self.assertNotIn("Content-Disposition", response.headers)
		self.assertTrue(record.call_args.kwargs["force"])

	def test_successful_document_read_preserves_returned_document_identity(self):
		from dinext_common.infosec import access_events

		target = access_events.Target("DocType", "Issue", "CASE-1", "read", "desk")
		document = frappe._dict(doctype="Issue", name="CASE-1", creation="2026-12-03 08:30:00.123456")
		for payload, expected in (
			({"docs": [document]}, document.creation),
			({"message": {**document}}, document.creation),
			({"data": SimpleNamespace(**document)}, document.creation),
			({"data": {**document, "name": "CASE-2"}}, None),
			({"message": [document]}, None),
		):
			with (
				self.subTest(payload=payload),
				_patch_local("response", payload),
				patch.object(access_events, "make_event") as make_event,
				patch.object(access_events, "record_observation"),
			):
				access_events.record_response(target, Response(status=206))
				actual = make_event.call_args.kwargs
				self.assertEqual(actual["details"].get("document_created_at"), expected)
				self.assertEqual(actual["target_creation"], expected)
				self.assertEqual(actual["target_kind"], "document")
				self.assertEqual(actual["response_status"], 206)

	def test_list_filter_does_not_supply_a_document_identity(self):
		from dinext_common.infosec import access_events

		target = access_events.Target("DocType", "Issue", "CASE-1", "list", "desk")
		with patch.object(access_events, "record_observation") as record:
			access_events.record_response(target, Response(status=200))
		event = record.call_args.args[0]
		self.assertEqual(event.target_name, "CASE-1")
		self.assertEqual(event.context["target_kind"], "doctype")

	def test_protected_document_mutation_uses_the_resolved_scope_and_creation(self):
		from dinext_common.infosec import access_events

		target = access_events.Target("DocType", "Issue", "CASE-1", "write", "rest")
		doc = SimpleNamespace(doctype="Issue", name="CASE-1", flags=frappe._dict(), creation="2026-12-03 08:30:00")
		with (
			_patch_local("request", Mock()),
			_patch_local("infosec_access_target", target),
			_patch_local("infosec_document_mutations", set()),
			patch.object(access_events, "is_enabled", side_effect=AssertionError("The scope was already resolved")),
			patch.object(access_events, "make_event") as make_event,
			patch.object(access_events, "record_change") as record,
		):
			access_events.record_document_mutation(doc)
			access_events.record_document_mutation(doc)
		record.assert_called_once_with(make_event.return_value, force=True)
		self.assertEqual(make_event.call_args.kwargs["details"]["document_created_at"], doc.creation)
		self.assertEqual(make_event.call_args.kwargs["target_creation"], doc.creation)
		self.assertEqual(make_event.call_args.kwargs["target_kind"], "document")


class TestAuditAuthentication(TestCase):
	def test_native_logout_stages_the_correct_event_and_reuses_it_after_commit(self):
		from dinext_common.infosec import auth_events

		session = frappe._dict(user="reader@example.invalid", sid="synthetic-sid", data={
			"creation": "2026-12-03T08:30:00+00:00",
		})
		commit_callbacks = Mock()
		with (
			_patch_local("session", session),
			_patch_local("infosec_logout", None),
			patch.object(frappe, "db", SimpleNamespace(after_commit=commit_callbacks)),
			patch.object(auth_events, "is_enabled", return_value=True),
			patch.object(auth_events, "session_reference", return_value="safe-reference"),
			patch.object(auth_events, "record_change") as stage,
			patch.object(auth_events, "record_observation") as observe,
		):
			auth_events.before_logout(Mock())
			auth_events.activity_log_inserted(SimpleNamespace(operation="Logout", status="Success", user="other@example.invalid"))
			stage.assert_not_called()
			log = SimpleNamespace(operation="Logout", status="Success", user=session.user)
			auth_events.activity_log_inserted(log)
			auth_events.activity_log_inserted(log)
			stage.assert_called_once()
			event = stage.call_args.args[0]
			self.assertEqual((event.kind, event.outcome, event.session_id), ("session.logout", "success", "safe-reference"))
			self.assertEqual(event.details["started_at"], "2026-12-03T08:30:00+00:00")
			self.assertNotIn("synthetic-sid", event.external_id)
			commit_callbacks.add.call_args.args[0]()
			auth_events.after_request(SimpleNamespace(path="/api/method/logout"), Response(status=200))
		observe.assert_not_called()

	def test_logout_uses_the_reserve_when_in_transaction_storage_fails(self):
		from dinext_common.infosec import auth_events

		session = frappe._dict(user="reader@example.invalid", sid="synthetic-sid", data={})
		with (
			_patch_local("session", session),
			_patch_local("infosec_logout", None),
			patch.object(auth_events, "is_enabled", return_value=True),
			patch.object(auth_events, "session_reference", return_value="safe-reference"),
			patch.object(auth_events, "record_change", side_effect=auth_events.AuditUnavailable),
			patch.object(auth_events, "record_observation") as observe,
			patch.object(auth_events.frappe, "qb", Mock()),
		):
			failing_log = SimpleNamespace(operation="Logout", status="Success", user="reader@example.invalid")
			auth_events.before_logout(Mock())
			auth_events.activity_log_inserted(failing_log)
			auth_events.frappe.qb.from_.return_value.select.return_value.where.return_value.limit.return_value.run.return_value = []
			auth_events.after_request(SimpleNamespace(path="/api/method/logout"), Response(status=200))
		observe.assert_called_once()
		self.assertEqual(observe.call_args.args[0].outcome, "success")
		self.assertTrue(observe.call_args.kwargs["force"])

	def test_login_routes_and_safe_metadata(self):
		from dinext_common.infosec import auth_events

		self.assertTrue(auth_events.is_login("/api/method/login", {}))
		self.assertTrue(auth_events.is_login("/", {"cmd": "login"}))
		self.assertFalse(auth_events.is_login("/app", {}))
		data = auth_events.login_details({"usr": "site-auditor", "pwd": "sentinel", "otp": "000000"}, "other", "OTP App")
		self.assertEqual(data, {"login": "site-auditor", "method": "password", "factor": "OTP App", "phase": "verification"})

	def test_pending_second_factor_is_distinct_from_success(self):
		from dinext_common.infosec.auth_events import login_result

		self.assertEqual(login_result(200, {"verification": {"method": "Email"}, "tmp_id": "sentinel"}), ("session.second_factor", "pending"))
		self.assertEqual(login_result(401, {}), ("session.login", "denied"))
		self.assertEqual(login_result(200, {"message": "Password Reset"}), ("session.login", "pending"))
		self.assertIsNone(login_result(200, {"message": "Logged In"}))

	def test_unavailable_audit_stops_login_gate(self):
		from dinext_common.infosec import auth_events

		with (
			patch.object(auth_events, "is_enabled", return_value=True),
			patch.object(auth_events, "_login_event", return_value=Mock()),
			patch.object(auth_events, "record_observation", side_effect=auth_events.AuditUnavailable),
			patch.object(auth_events, "unavailable", side_effect=RuntimeError("unavailable")),
		):
			with self.assertRaisesRegex(RuntimeError, "unavailable"):
				auth_events.before_login(SimpleNamespace(user="site-auditor"))

	def test_native_session_start_stages_success_before_the_native_insert(self):
		from dinext_common.infosec import auth_events

		native = Mock(return_value="inserted")
		transaction = Mock()
		writes = Mock()
		writes.attach_mock(native, "insert")
		writes.attach_mock(transaction, "audit")
		session = SimpleNamespace(user="site-auditor", sid="test-session")
		event = object()
		with (
			patch.object(auth_events, "_login_event", return_value=event),
			patch.object(auth_events, "session_reference", return_value="safe-reference"),
			patch.object(auth_events, "record_change", transaction),
			patch.object(auth_events, "_session_transaction", return_value=SimpleNamespace()),
		):
			self.assertEqual(auth_events._insert_session_with_audit(native, session), "inserted")
		self.assertEqual([call[0] for call in writes.mock_calls], ["audit", "insert"])

	def test_native_session_start_records_correlated_fallback_before_insert(self):
		from dinext_common.infosec import auth_events

		session = SimpleNamespace(user="site-auditor", sid="test-session")
		state = SimpleNamespace()
		pending, success = object(), object()
		with (
			patch.object(auth_events, "_login_event", side_effect=[success, pending]) as event,
			patch.object(auth_events, "session_reference", return_value="safe-reference"),
			patch.object(auth_events, "_session_transaction", return_value=state),
			patch.object(auth_events, "record_change", side_effect=auth_events.AuditUnavailable),
			patch.object(auth_events, "record_observation") as observe,
		):
			auth_events._insert_session_with_audit(Mock(), session)
		self.assertEqual(event.call_args.kwargs["external_id"], "login-pending:safe-reference")
		observe.assert_called_once_with(pending)
		self.assertEqual(state.terminal_event, success)
