from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe
from werkzeug.wrappers import Response

from dinext_common.infosec import privacy_access as access


def resource(**overrides):
	return frappe._dict(dict(
		name="contact-record", source_doctype="Contact", personal_data_source="contacts",
		protect_native=1, website_route="/portal/contact/{name}", rpc_method="test_app.api.contact",
		operation="read",
	) | overrides)


class TestPrivacyAccess(TestCase):
	def test_channels_select_same_resource_before_processing(self):
		for path, method, params, op in (
			("/portal/contact/private@example.test", "GET", {}, "read"),
			("/api/method/test_app.api.contact", "POST", {}, "read"),
			("/anything", "POST", {"cmd": "test_app.api.contact"}, "read"),
			("/api/resource/Contact", "GET", {}, "list"),
			("/api/v2/document/Contact/private@example.test/", "HEAD", {}, "read"),
			("/printview", "GET", {"doctype": "Contact", "name": "private@example.test"}, "print"),
			("/api/method/frappe.utils.print_format.download_multi_pdf", "POST", {"doctype": {"Contact": ["C1"]}}, "download"),
		):
			with self.subTest(path=path):
				matches = access.match_request(path, method, params, [resource()])
				self.assertEqual([(m.resource.name, m.operation) for m in matches], [("contact-record", op)])

	def test_exact_routes_and_single_segment_only(self):
		for path in ("/portal/contact", "/portal/contact/a/b", "/portal/contact-prefix/a", "/api/method/test_app.api.contacts"):
			self.assertEqual(access.match_request(path, "GET", {}, [resource()]), [])

	def test_native_request_form_is_exempt_from_privacy_resource_admission(self):
		rule = resource(website_route="/request-data/{name}")
		self.assertEqual(access.match_request("/request-data/new", "GET", {}, [rule]), [])

	def test_private_download_checks_all_attached_doctypes(self):
		with patch.object(access, "attachment_doctypes", return_value={"Contact", "Issue"}):
			for path, params in (("/private/files/example.txt", {}), ("/api/method/frappe.handler.download_file", {"file_url": "/private/files/example.txt"})):
				self.assertEqual([m.operation for m in access.match_request(path, "GET", params, [resource()])], ["download"])

	def test_overlapping_native_and_rpc_require_same_consent_once(self):
		rule = resource(rpc_method="frappe.client.get")
		matches = access.match_request("/api/method/frappe.client.get", "GET", {"doctype": "Contact", "name": "C1"}, [rule])
		self.assertEqual(len(matches), 1)
		self.assertEqual(matches[0].evidence_kind, "native")

	def test_native_web_form_operations_bind_to_the_form_doc_type(self):
		with patch.object(access.frappe, "get_cached_value", return_value="Contact"):
			for endpoint, params, expected in (
				("get_web_form_list", {"web_form": "contacts"}, "list"),
				("accept", {"web_form": "contacts", "data": '{"name":"C1"}'}, "write"),
				("accept", {"web_form": "contacts", "data": "{}"}, "create"),
				("delete_multiple", {"web_form_name": "contacts"}, "delete"),
			):
				path = "/api/method/frappe.website.doctype.web_form.web_form." + endpoint
				self.assertEqual([m.operation for m in access.match_request(path, "POST", params, [resource()])],
					[expected])
			rule = resource(web_form_routes=["/contact-lookup"])
			matches = access.match_request("/contact-lookup/view", "GET", {}, [rule])
			self.assertEqual([(match.operation, match.channel) for match in matches], [("read", "website")])

	def test_mixed_returned_rows_have_no_object_or_owner_id(self):
		answer = access.row_evidence([{"name":"C1","first_name":"One"}, {"name":"C2","first_name":"Two","last_name":"Three"}], {"first_name"}, {"C1":"me", "C2":"them"}, "me")
		self.assertEqual(answer, {"disclosed": True, "fields": ("first_name",), "relation": "mixed"})
		self.assertEqual(access.row_evidence([], {"first_name"}, {}, "me"), {})
		self.assertEqual(access.row_evidence([{"name":"C1"}], {"first_name"}, {"C1":"me"}, "me"), {})
		self.assertEqual(access.row_evidence([{"name":"C3","first_name":"S"}], {"first_name"}, {}, "me")["relation"], "unknown")

	def test_only_unambiguous_native_projection_proves_fields_and_owner(self):
		real = {"message": {"keys": ["name", "first_name"], "values": [["C1", "One"]]}}
		self.assertEqual(access.native_rows(real, {}), [{"name": "C1", "first_name":"One"}])
		self.assertEqual(access.native_rows(real, {"fields": '["owner as name","last_name AS first_name"]'}), [])
		self.assertEqual(access.native_rows({"message": 4}, {}), [])

	def test_denial_with_record_name_in_native_error_is_generic_and_audited_once(self):
		match = access.Match(resource(), "read", "rest", "native")
		request = SimpleNamespace(method="GET", path="/api/resource/Contact/hidden")
		local = SimpleNamespace(privacy_matches=[match])
		response = Response("no such record private@example.test", status=404)
		with patch.object(access.frappe, "local", local), patch.object(access, "emit_access") as emit, patch.object(access, "_", side_effect=str):
			access.after_request(request, response)
			access.after_request(request, response)
		self.assertEqual(response.status_code, 403)
		self.assertNotIn(b"private@", response.get_data())
		self.assertEqual(emit.call_count, 1)
		self.assertEqual(emit.call_args.args[1], "denied")

	def test_audit_failure_suppresses_successful_body_and_acceleration(self):
		match = access.Match(resource(), "read", "rest", "native")
		request = SimpleNamespace(method="HEAD", path="/api/resource/Contact/C1")
		response = Response("value", status=200, headers={"X-Accel-Redirect": "/private/hidden"})
		with patch.object(access.frappe, "local", SimpleNamespace(privacy_matches=[match])), patch.object(access, "emit_access", side_effect=RuntimeError):
			access.after_request(request, response)
		self.assertEqual(response.status_code, 503)
		self.assertNotIn("X-Accel-Redirect", response.headers)
		self.assertNotIn(b"value", response.get_data())

	def test_public_file_is_stopped_before_native_writer(self):
		class Writer:
			def before_insert(self):
				self.written = True

		class TestFile(access.PrivacyAttachmentMixin, frappe._dict, Writer):
			set = dict.__setitem__

		file = TestFile(attached_to_doctype="Contact", is_private=1, file_url="/files/public.txt")
		with patch("dinext_common.infosec.privacy_settings.resources_enabled", return_value=True), patch.object(access, "resource_index", return_value=[resource()]), patch.object(access, "_", side_effect=str):
			with self.assertRaises(frappe.ValidationError):
				file.before_insert()
		self.assertFalse(file.written)

	def test_scoped_website_denial_links_to_terms(self):
		request = SimpleNamespace(method="GET", path="/me", headers={"Accept":"text/html"})
		for is_desk, route in ((False, "/privacy-consents"), (True, "/app/my-personal-data")):
			with self.subTest(is_desk=is_desk):
				local = SimpleNamespace(
					privacy_matches=[access.Match(resource(), "read", "website", "handler")], privacy_consent_denied=True,
				)
				response = Response(status=403)
				with (
					patch.object(access.frappe, "local", local), patch.object(access, "emit_access"),
					patch.object(access.privacy_settings, "desk_user", return_value=is_desk),
					patch("dinext_common.infosec.privacy_consent._", side_effect=str),
				):
					access.after_request(request, response)
				self.assertEqual(response.status_code, 403)
				self.assertEqual(response.mimetype, "text/html")
				self.assertIn(f'href="{route}"'.encode(), response.get_data())

	def test_explicit_rpc_evidence_belongs_only_to_matched_source(self):
		match = access.Match(resource(), "read", "rest", "handler")
		local = SimpleNamespace(privacy_matches=[match])
		with patch.object(access.frappe, "local", local):
			access.confirm_returned_rows("User", [{"name": "X", "first_name": "S"}])
			self.assertFalse(getattr(local, "privacy_rows", None))
			access.confirm_returned_rows("Contact", [{"name": "C1", "first_name": "Secret"}])
		self.assertEqual(local.privacy_rows, {"Contact": [{"name": "C1", "first_name": None}]})

	def test_worker_rechecks_consent_before_native_print(self):
		with patch("dinext_common.infosec.privacy_settings.resources_enabled", return_value=True), patch.object(access, "resource_index", return_value=[resource()]), patch("dinext_common.infosec.privacy_consent.enforce_consent", side_effect=frappe.PermissionError):
			with self.assertRaises(frappe.PermissionError):
				access.guard_queued_print("frappe.utils.print_format._download_multi_pdf", {"doctype": {"Contact":["C1"]}})

	def test_website_record_needs_native_permission_after_consent(self):
		rule = resource()
		request = SimpleNamespace(method="GET", path="/portal/contact/C1")
		local = SimpleNamespace(request=request, form_dict={})
		doc = SimpleNamespace(has_permission=lambda right: False)
		with patch.object(access.frappe, "local", local), patch.object(access, "_matches", return_value=access.match_request(request.path, request.method, {}, [rule])), patch("dinext_common.infosec.privacy_consent.enforce_consent"), patch.object(access.frappe, "get_doc", return_value=doc), patch.object(access.frappe, "has_website_permission", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				access.after_authentication()

	def test_native_method_through_upload_dispatcher_is_also_covered(self):
		rules = [resource(rpc_method="sample_app.portal.result")]
		matches = access.match_request("/api/method/upload_file", "POST", {"method": "sample_app.portal.result"}, rules)
		self.assertEqual([m.resource.name for m in matches], ["contact-record"])

	def test_single_native_record_uses_durable_references_and_returned_field_names_only(self):
		request = SimpleNamespace(method="GET", path="/api/resource/Contact/user@example.test")
		match = access.Match(resource(), "read", "rest", "native")
		source = SimpleNamespace(source_doctype="Contact")
		local = SimpleNamespace(privacy_matches=[match])
		response = Response('{"data":{"name":"user@example.test","first_name":"SENSITIVE","phone":"654"}}', mimetype="application/json")
		def ref(doctype, name, *, independent):
			self.assertTrue(independent)
			return {"User":"opaque-owner", "Contact":"opaque-contact"}[doctype]
		with (
			patch.object(access.frappe, "local", local),
			patch.object(access.frappe, "form_dict", {}),
			patch.object(access.frappe, "session", SimpleNamespace(user="actor")),
			patch.object(access.frappe, "get_doc", return_value=source),
			patch("dinext_common.infosec.privacy_sources.allowed_fieldnames", return_value=("first_name",)),
			patch("dinext_common.infosec.privacy_sources.subjects_for_documents", return_value={"user@example.test":"other"}),
			patch("dinext_common.infosec.privacy_events.opaque_reference", side_effect=ref),
			patch.object(access, "emit_access") as emit,
		):
			access.after_request(request, response)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(emit.call_args.kwargs, {"response_status":200, "disclosed": True,
			"fields":("first_name",), "relation":"foreign", "owner_id":"opaque-owner", "target_id":"opaque-contact"})
