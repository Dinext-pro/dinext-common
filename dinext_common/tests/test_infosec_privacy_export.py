"""Subject exports must be bound to a verified session and a validated source."""
import unittest
from unittest.mock import patch

import frappe


class TestPrivacyExport(unittest.TestCase):
	def test_native_prior_file_is_closed_when_the_managed_policy_is_active(self):
		from dinext_common.infosec import privacy_export as exports

		native_url = "/private/files/Personal-Data-Example-8d5a7f1.json"
		alias = frappe._dict(file_url=native_url, attached_to_doctype="Issue")
		with patch.object(exports, "enabled", return_value=True):
			self.assertTrue(exports.is_export_attachment(alias))
		with patch.object(exports, "enabled", return_value=False):
			self.assertFalse(exports.is_export_attachment(alias))

	def test_only_nonsecret_physical_scalars_can_be_selected(self):
		from dinext_common.infosec import privacy_sources

		for name, kind in (
			("first_name", "Data"), ("custom_role_level", "Int"), ("date_of_joining", "Date")
		):
			self.assertTrue(privacy_sources.selectable(frappe._dict(fieldname=name, fieldtype=kind)))
		for name, kind in (
			("custom_api_key", "Data"), ("reset_password_key", "Small Text"), ("token", "Data"),
			("sid", "Data"), ("new_password", "Password"), ("avatar", "Attach Image"),
			("entries", "Table"), ("notes", "HTML Editor"), ("configuration", "JSON"),
		):
			self.assertFalse(privacy_sources.selectable(frappe._dict(fieldname=name, fieldtype=kind)))
		self.assertFalse(privacy_sources.selectable(frappe._dict(fieldname="address", fieldtype="Data", is_virtual=1)))

	def test_session_identity_rejects_guest_impersonation_and_a_different_subject(self):
		from dinext_common.infosec import privacy_export

		for user, impersonator, requested in (
			("Guest", None, None), ("a@example.test", "Administrator", None),
			("a@example.test", None, "b@example.test"),
		):
			with self.subTest(user=user, impersonator=impersonator, requested=requested):
				session = frappe._dict(user=user, data={"impersonated_by": impersonator})
				with patch.object(privacy_export, "frappe", frappe._dict(session=session, PermissionError=frappe.PermissionError)):
					with self.assertRaises(frappe.PermissionError):
						privacy_export.session_subject(requested)


class TestPrivacyExportOnSite(unittest.TestCase):
	"""All synthetic data and private Files are rolled back after each case."""

	def setUp(self):
		from uuid import uuid4
		from dinext_common.infosec import privacy_export

		self.export = privacy_export
		self.key = uuid4().hex[:12]
		self.origin = frappe.session.user
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, self.origin)
		self.addCleanup(frappe.db.rollback)
		self.actor = self.seed("User", self.key + "@example.invalid", enabled=1, first_name="Субъект",
			user_type="Website User", email=self.key + "@example.invalid").name
		self.other = self.seed("User", "other-" + self.key + "@example.invalid", enabled=1, first_name="Другой",
			user_type="Website User", email="other-" + self.key + "@example.invalid").name
		self.addCleanup(frappe.clear_cache, user=self.actor)
		self.addCleanup(frappe.clear_cache, user=self.other)
		self.enterContext(patch.object(privacy_export, "enabled", return_value=True))
		# Observe the native queue boundary and prevent an external worker from seeing uncommitted fixtures.
		self.queue = self.enterContext(patch.object(frappe, "enqueue", autospec=True))
		self.enterContext(patch("dinext_common.infosec.privacy_events.settings.is_enabled", return_value=False))
		self.record = self.enterContext(patch("dinext_common.infosec.privacy_events.record_export", autospec=True))

	def seed(self, doctype, name, **fields):
		return self._insert(frappe.get_doc({"doctype": doctype, "name": name, "owner": "Administrator", **fields}))

	def _insert(self, doc):
		doc.db_insert()
		return doc

	def source(self, title, dt, relation, fields, **options):
		from dinext_common.infosec.privacy_sources import SOURCE

		doc = frappe.get_doc({
			"doctype": SOURCE, "source_title": title, "source_doctype": dt, "enabled": 1,
			"relation_type": relation, "allowed_fields": [{"source_field": name} for name in fields],
			**options,
		})
		with patch("dinext_common.infosec.settings.can", return_value=True):
			return doc.insert(ignore_permissions=True)

	def test_native_web_form_queues_and_delivers_when_managed_exports_are_off(self):
		from frappe.website.doctype.web_form.web_form import accept

		frappe.db.set_value("User", self.actor, "full_name", "Synthetic data request")
		payload = frappe.as_json({"user": self.actor})
		with (
			patch.object(frappe, "enqueue_doc", autospec=True) as queue,
			patch.object(frappe, "sendmail", autospec=True) as mail,
			patch.object(frappe.local, "flags", frappe.flags.copy()),
		):
			with self.assertRaises(frappe.PermissionError):
				accept("request-data", payload)
			self.assertFalse(frappe.db.exists(self.export.REQUEST, {"user": self.actor}))
			queue.assert_not_called()
			with patch.object(self.export, "enabled", return_value=False):
				request = accept("request-data", payload)
				self.assertFalse(self.export.managed_name(request.name))
				self.assertTrue(frappe.db.exists(self.export.REQUEST, request.name))
				queue.assert_called_once()
				self.assertEqual(queue.call_args.args, (request.doctype, request.name, "generate_file_and_send_mail"))
				request.generate_file_and_send_mail(queue.call_args.kwargs["personal_data"])
				mail.assert_called_once()
				self.assertEqual(mail.call_args.kwargs["recipients"], self.actor)
				self.assertEqual(mail.call_args.kwargs["template"], "download_data")
				self.assertTrue(frappe.db.exists("File", {
					"attached_to_doctype": request.doctype, "attached_to_name": request.name,
					"is_private": 1, "owner": self.actor,
				}))

	def test_request_and_delivery_apply_current_owner_and_policy(self):
		import json
		from dinext_common.infosec import privacy_sources

		key = self.key
		direct = self.source("Профиль " + key, "User", "User record", ["first_name"], allow_self_service=1)
		through = self.source("Задачи " + key, "ToDo", "Intermediate link", ["status", "priority"],
			allow_self_service=1, intermediate_doctype="Assignment Rule", link_field="assignment_rule",
			user_link_field="last_user")
		ours = self.seed("Assignment Rule", "ours-" + key, last_user=self.actor)
		theirs = self.seed("Assignment Rule", "theirs-" + key, last_user=self.other)
		rows = []
		for idx, (rule, status) in enumerate(((ours.name, "Open"), (ours.name, "Closed"), (theirs.name, "Cancelled"), (None, "Open"))):
			rows.append(self.seed("ToDo", f"{key}-{idx}", assignment_rule=rule, status=status, priority="High"))
		self.assertEqual(privacy_sources.subjects_for_documents(through, [row.name for row in rows]), {
			rows[0].name: self.actor, rows[1].name: self.actor, rows[2].name: self.other,
		})
		frappe.set_user(self.actor)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": self.export.REQUEST, "user": self.other}).insert(ignore_permissions=True)
		req = self.export.request_export()
		generation_jobs = [entry for entry in self.queue.call_args_list if entry.args == ("dinext_common.infosec.privacy_export.generate",)]
		self.assertEqual(len(generation_jobs), 1)
		self.assertEqual(generation_jobs[0].kwargs, {
			"request_name": req, "queue": "long", "job_id": req, "enqueue_after_commit": True,
		})
		self.export.generate(req)
		self.export.generate(req)
		attachments = frappe.get_all("File", filters={"attached_to_doctype": self.export.REQUEST, "attached_to_name": req}, pluck="name")
		self.assertEqual(len(attachments), 1)
		file = frappe.get_doc("File", attachments[0])
		self.assertTrue(file.is_private)
		self.assertFalse(file.is_downloadable())
		self.assertFalse(file.has_permission("read"))
		self.assertEqual(frappe.get_list("File", filters={"name": file.name}, pluck="name"), [])
		with self.assertRaises(frappe.PermissionError):
			file.get_content()
		with patch.object(privacy_sources, "subject_pages", wraps=privacy_sources.subject_pages) as pages:
			response = self.export.download(req)
		self.assertTrue(pages.call_args_list)
		self.assertTrue(all(not call.args[2] for call in pages.call_args_list))
		self.assertEqual(response.data, b"")
		from types import SimpleNamespace
		from werkzeug.wrappers import Response
		self.export.audit_download_response(SimpleNamespace(method="GET"), Response("metadata"))
		self.assertEqual([c.args[0] for c in self.record.call_args_list], ["request", "generate"])
		response = self.export.download(req)
		self.export.audit_download_response(SimpleNamespace(method="GET"), response)
		self.export.audit_download_response(SimpleNamespace(method="GET"), response)
		body = json.loads(response.data)
		self.assertEqual(body[direct.source_title], [{"first_name": "Субъект"}])
		self.assertEqual(body[through.source_title], [{"status": "Open", "priority": "High"}, {"status": "Closed", "priority": "High"}])
		self.assertIn("Субъект".encode(), response.data)
		self.assertIn("no-store", response.headers["Cache-Control"])
		self.assertTrue({direct.name, through.name}.issubset(self.record.call_args.kwargs["sources"]))
		from frappe.core.doctype.file.file import File
		self.assertNotIn("Субъект", File.get_content(file))
		with patch.object(self.export, "enabled", return_value=False):
			self.assertFalse(file.is_downloadable())
			with self.assertRaises(frappe.PermissionError):
				self.export.download(req)
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(self.export.REQUEST, req).generate_file_and_send_mail({"ignored": "old payload"})
		for user, impersonator in (("Guest", None), (self.other, None), (self.actor, "Administrator")):
			frappe.set_user(user)
			if impersonator:
				frappe.session.data = {"impersonated_by": impersonator}
			with self.assertRaises(frappe.PermissionError):
				self.export.download(req)
		frappe.set_user(self.actor)
		frappe.db.savepoint("before_source_change")
		frappe.db.delete("Personal Data Source Field", {"name": through.allowed_fields[-1].name})
		with self.assertRaises(frappe.PermissionError):
			self.export.download(req)
		frappe.db.rollback(save_point="before_source_change")
		frappe.db.set_value(privacy_sources.SOURCE, direct.name, "source_title", "Renamed " + self.key)
		with self.assertRaises(frappe.PermissionError):
			self.export.download(req)
		frappe.db.set_value(privacy_sources.SOURCE, direct.name, "source_title", direct.source_title)
		frappe.db.set_value(privacy_sources.SOURCE, direct.name, "enabled", 0)
		with self.assertRaises(frappe.PermissionError):
			self.export.download(req)
		self.assertEqual([c.args[0] for c in self.record.call_args_list], ["request", "generate", "download"])
		frappe.db.set_value(privacy_sources.SOURCE, direct.name, "enabled", 1)
		frappe.db.set_value("Personal Data Source Field", through.allowed_fields[0].name, "source_field", "removed_field")
		with self.assertRaises(frappe.ValidationError):
			self.export.download(req)
		new = self.export.request_export()
		self.export.generate(new)
		self.assertEqual(frappe.db.get_value(self.export.REQUEST, new, self.export.STATUS), "Failed")
		self.assertFalse(frappe.db.exists("File", {"attached_to_doctype": self.export.REQUEST, "attached_to_name": new}))

	def test_default_read_and_explicit_self_grant_for_level_zero_only(self):
		from dinext_common.infosec import privacy_sources as src

		# Assignment Rule grants native read to System Manager. A portal user has no read grant.
		doc = self.seed("Assignment Rule", "assigned-" + self.key, last_user=self.actor, priority=17, disabled=0)
		source = self.source("Private " + self.key, "Assignment Rule", "Direct User link",
			["priority", "disabled"], link_field="last_user")
		frappe.set_user(self.actor)
		meta = frappe.get_meta("Assignment Rule")
		def values():
			return [{name: row.get(name) for name in fields} for row, fields in
				src.authorized_rows(source, meta, self.actor, include_values=True)]
		with patch.object(meta.get_field("disabled"), "permlevel", 1):
			self.assertEqual(values(), [])
			source.allow_self_service = 1
			self.assertEqual(values(), [{"priority": 17}])
		frappe.db.set_value("Assignment Rule", doc.name, "last_user", self.other)
		self.assertEqual(values(), [])

	def test_failure_after_file_insert_cannot_publish_partial_results(self):
		frappe.set_user(self.actor)
		req = self.export.request_export()
		def fail_generation(operation, **kwargs):
			if operation == "generate":
				raise RuntimeError("synthetic storage interruption")
		self.record.side_effect = fail_generation
		self.export.generate(req)
		self.assertEqual(frappe.db.get_value(self.export.REQUEST, req, self.export.STATUS), "Failed")
		self.assertFalse(frappe.db.exists("File", {"attached_to_doctype": self.export.REQUEST, "attached_to_name": req}))
		with self.assertRaises(frappe.PermissionError):
			self.export.download(req)
