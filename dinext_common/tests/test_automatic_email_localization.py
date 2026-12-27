import json
from email import policy
from email.parser import Parser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.core.doctype.user.user import _get_user_for_update_password
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.modules.import_file import import_doc
from frappe.tests.utils import FrappeTestCase
from frappe.translate import clear_cache
from frappe.utils import add_to_date, now_datetime

from dinext_common.email_localization import (
	dinext_email_translate,
	email_language,
	email_languages,
	jinja_email_translator,
)
from dinext_common.infosec import admin_events, recorder, settings
from dinext_common.setup import login_email


def access_fixtures():
	path = Path(frappe.get_app_path("dinext_common", "fixtures", "email_template.json"))
	return [doc for doc in json.loads(path.read_text()) if doc["name"] in login_email.DEFAULT_TEMPLATES.values()]


class TestEmailLocalization(FrappeTestCase):
	def setUp(self):
		frappe.db.savepoint("email_localization_test")
		self.addCleanup(clear_cache)
		self.addCleanup(setattr, frappe.local, "system_settings", None)
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		self.addCleanup(lambda: frappe.db.rollback(save_point="email_localization_test"))

	def new_user(self, language):
		return frappe.get_doc({
			"doctype": "User",
			"email": f"localized-mail-{frappe.generate_hash(length=12)}@example.invalid",
			"first_name": "Dinext & Test",
			"language": language,
			"send_welcome_email": 0,
		}).insert(ignore_permissions=True)

	def language_settings(self, language="ru"):
		frappe.db.set_single_value("System Settings", "language", language)
		frappe.local.system_settings = None
		self.addCleanup(setattr, frappe.local, "system_settings", None)

	def install_access_templates(self):
		# Reproduce the fixture boundary without touching the rest of the site fixtures.
		with patch.dict(frappe.flags, {"in_fixtures": True}):
			for doc in access_fixtures():
				import_doc(doc)
		login_email.assign_default_templates()

	def test_per_string_fallback_variant_and_context(self):
		catalogs = {
			"fr-CA": {"Some text:Account": "Texte", "Keep English": "Keep English"},
			"ru": {"Some text": "Текст", "Keep English": "Перевод", "Next line": "Следующая строка"},
			"en": {},
		}
		self.language_settings()
		user = self.new_user("en")
		with patch("dinext_common.email_localization.get_all_translations", side_effect=catalogs.__getitem__):
			self.assertEqual(dinext_email_translate("Next line", user.name), "Next line")
			frappe.db.set_value("User", user.name, "language", "fr-CA")
			with email_language(user.name) as translate:
				self.assertEqual(translate("Some text", context="Account"), "Texte")
				self.assertEqual(translate("Keep English"), "Keep English")
				self.assertEqual(translate("Next line"), "Следующая строка")
				self.assertEqual(translate("English only"), "English only")
				jinja_translate = jinja_email_translator(translate)
				self.assertEqual(jinja_translate("Some text", context="Account"), "Texte")
				with patch.object(frappe, "_", return_value="Explicit language") as native:
					self.assertEqual(jinja_translate("Some text", "de", "Account"), "Explicit language")
					native.assert_called_once_with("Some text", lang="de", context="Account")
			frappe.db.set_value("User", user.name, "language", None)
			self.assertEqual(dinext_email_translate("Next line", user.name), "Следующая строка")

	def test_uses_user_translation_and_restores_language_on_error(self):
		self.language_settings()
		user = self.new_user("en")
		frappe.get_doc(
			doctype="Translation", language="ru", source_text="Fixture first access label",
			translated_text="Перевод администратора", context="Localized Mail Test",
		).insert(ignore_permissions=True)
		self.addCleanup(clear_cache)
		frappe.db.set_value("User", user.name, "language", "ru-RU")
		before = frappe.local.lang
		with self.assertRaises(RuntimeError), email_language(user.name) as translate:
			self.assertEqual(translate("Fixture first access label", context="Localized Mail Test"), "Перевод администратора")
			raise RuntimeError("render failed")
		self.assertEqual(frappe.local.lang, before)

	def test_install_and_update_preserve_site_edits_and_assignments(self):
		self.language_settings()
		self.assertEqual(len(access_fixtures()), 2)
		for row in access_fixtures():
			frappe.db.delete("Email Template", {"name": row["name"]})
			self.assertTrue(login_email.is_known_login_template(row["name"], row))
		frappe.db.set_single_value("System Settings", dict.fromkeys(login_email.DEFAULT_TEMPLATES))
		self.install_access_templates()
		for field, name in login_email.DEFAULT_TEMPLATES.items():
			self.assertTrue(frappe.db.exists("Email Template", name))
			self.assertEqual(frappe.db.get_single_value("System Settings", field), name)

		welcome = next(doc for doc in access_fixtures() if doc["name"] == login_email.WELCOME_TEMPLATE)
		with patch.dict(frappe.flags, {"in_fixtures": True}):
			import_doc(dict(welcome, subject="New shipped subject"))
		self.assertEqual(frappe.db.get_value("Email Template", welcome["name"], "subject"), "New shipped subject")

		legacy = frappe.get_doc({
			"doctype": "Email Template", "name": "Former access " + frappe.generate_hash(length=8),
			"subject": "Known old copy", "response_html": "<p>Original</p>", "use_html": 1,
		}).insert(ignore_permissions=True)
		old_versions = {legacy.name: login_email.template_fingerprint(legacy)}
		with patch.dict(login_email.LEGACY_TEMPLATES, {login_email.WELCOME_TEMPLATE: old_versions}):
			frappe.db.set_single_value("System Settings", "welcome_email_template", legacy.name)
			login_email.assign_default_templates()
			self.assertEqual(frappe.db.get_single_value("System Settings", "welcome_email_template"), login_email.WELCOME_TEMPLATE)
			self.assertTrue(frappe.db.exists("Email Template", legacy.name))
			frappe.db.set_value("Email Template", legacy.name, "subject", "Edited old copy")
			frappe.db.set_single_value("System Settings", "welcome_email_template", legacy.name)
			frappe.db.set_single_value("System Settings", "reset_password_template", legacy.name)
			frappe.db.set_value(
				"Email Template", login_email.RESET_TEMPLATE,
				{"subject": "Local subject", "response": "Local plaintext", "use_html": 0},
			)
			self.install_access_templates()
		for field in login_email.DEFAULT_TEMPLATES:
			self.assertEqual(frappe.db.get_single_value("System Settings", field), legacy.name)
		reset = frappe.get_doc("Email Template", login_email.RESET_TEMPLATE)
		self.assertEqual((reset.subject, reset.response, reset.use_html), ("Local subject", "Local plaintext", 0))

	def test_native_access_mime_reset_link_and_queue_redaction(self):
		self.language_settings()
		for field, name in login_email.DEFAULT_TEMPLATES.items():
			frappe.db.delete("Email Template", {"name": name})
			frappe.db.set_single_value("System Settings", field, None)
		self.install_access_templates()
		for field, name in login_email.DEFAULT_TEMPLATES.items():
			self.assertEqual(frappe.db.get_system_setting(field), name)
		sender = "localized-transport@example.invalid"
		account = frappe.new_doc("Email Account")
		account.email_id = sender
		transport = Mock()

		with (
			patch.object(EmailAccount, "find_outgoing", return_value=account),
			patch.object(EmailAccount, "get_smtp_server", return_value=transport),
			patch.dict(frappe.flags, {"mute_emails": True, "testing_email": True}),
			patch.object(frappe.db, "commit"),
		):
			for language, welcome, reset in [
				("en", "Welcome to Dinext", "Reset your Dinext password"),
				("ru", "Добро пожаловать в Dinext", "Сброс пароля Dinext"),
			]:
				user = self.new_user(language)
				self.assertIsInstance(user, admin_events.AuditUser)
				self.assertEqual(email_languages(user.name)[0], language)
				frappe.local.lang = "ru" if language == "en" else "en"
				user.send_welcome_mail_to_user()
				welcome_queue = self.latest_queue(user.name)
				before = set(frappe.get_all("Email Queue Recipient", filters={"recipient": user.name}, pluck="parent"))
				link = user._reset_password(send_email=True)
				queue = self.latest_queue(user.name, exclude=before)
				for message, title in [(welcome_queue, welcome), (queue, reset)]:
					mime = Parser(policy=policy.default).parsestr(message.message)
					self.assertEqual(mime["Subject"], title)
					html = mime.get_body(("html",)).get_content()
					self.assertIn("Dinext &amp; Test", html)
					self.assertIn("prefers-color-scheme", html)
					self.assertIn("<v:roundrect", html)
					self.assertTrue(any(
						part.get_filename() == "dinext.png" and part["Content-ID"]
						and f"cid:{part['Content-ID'].strip('<>')}" in html
						for part in mime.walk() if part.get_content_type() == "image/png"
					))
					self.assertTrue("Dinext & Test" in mime.get_body(("plain",)).get_content())
					self.assertTrue(message.redact_message_after_send)
					self.assertEqual(mime["Reply-To"].addresses[0].addr_spec, sender)
				reset_mime = Parser(policy=policy.default).parsestr(queue.message)
				self.assertGreaterEqual(reset_mime.get_body(("html",)).get_content().count(link), 3)
				self.assertIn(link, reset_mime.get_body(("plain",)).get_content())
				key = parse_qs(urlsplit(link).query)["key"][0]
				self.assertEqual(_get_user_for_update_password(key, None).user, user.name)
				self.assertFalse(_get_user_for_update_password(key, None).get("message"))
				transport.session.sendmail.side_effect = OSError("synthetic mail transport failure")
				with self.assertRaises(OSError):
					queue.send(force_send=True)
				queue.reload()
				self.assertEqual(queue.status, "Not Sent")
				self.assertEqual(queue.retry, 1)
				self.assertFalse("redacted" in queue.message)
				transport.session.sendmail.side_effect = None
				queue.send(force_send=True)
				wire_mail = transport.session.sendmail.call_args.kwargs["msg"].decode()
				self.assertTrue(link in Parser(policy=policy.default).parsestr(wire_mail).get_body(("html",)).get_content())
				queue.reload()
				self.assertEqual(queue.status, "Sent")
				self.assertTrue(queue.message and "redacted" in queue.message.lower())
				self.assertTrue(key not in queue.message)
				self.assertEqual(Parser(policy=policy.default).parsestr(queue.message)["Subject"], reset)

			# Use the second synthetic user's live link through the normal password endpoint adapter.
			self.assertTrue(key)
			with (
				patch.object(settings, "is_enabled", return_value=True),
				patch.object(recorder, "record_change") as audit,
				patch.object(frappe.local, "login_manager", SimpleNamespace(login_as=Mock()), create=True),
			):
				admin_events.update_password("Only-for-testing-A92!", key=key)
				self.assertTrue(any(
					call.args[0].kind == "identity.password"
					and call.args[0].details.get("mechanism") == "reset_link"
					for call in audit.call_args_list
				))
			self.assertFalse(_get_user_for_update_password(key, None).user)

			frappe.db.set_single_value("System Settings", "reset_password_link_expiry_duration", 30)
			key = parse_qs(urlsplit(user._reset_password()).query)["key"][0]
			frappe.db.set_value("User", user.name, "last_reset_password_key_generated_on", add_to_date(now_datetime(), seconds=-31))
			self.assertTrue(_get_user_for_update_password(key, None).get("message"))

	def latest_queue(self, recipient, exclude=()):
		names = set(frappe.get_all("Email Queue Recipient", filters={"recipient": recipient}, pluck="parent")) - set(exclude)
		self.assertEqual(len(names), 1)
		return frappe.get_doc("Email Queue", names.pop())

