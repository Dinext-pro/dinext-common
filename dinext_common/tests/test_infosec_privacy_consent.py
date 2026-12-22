import unittest
from unittest.mock import patch

import frappe


def _patch_local(field, value):
	return patch.object(frappe.local, field, value, create=not hasattr(frappe.local, field))


class TestDecisionRevision(unittest.TestCase):
	def setUp(self):
		if not getattr(frappe.local, "site", None):
			self.enterContext(patch("frappe.translate.get_all_translations", return_value={}))

	def transition(self, previous, current, expected, requested):
		from dinext_common.infosec import privacy_consent
		return privacy_consent.transition_needed(previous, current, expected, requested)

	def test_only_one_transition_from_the_displayed_revision(self):
		self.assertTrue(self.transition(None, 0, 0, "accept"))
		self.assertFalse(self.transition("accept", 1, 0, "accept"))
		self.assertTrue(self.transition("accept", 1, 1, "withdraw"))
		with self.assertRaises(frappe.TimestampMismatchError):
			self.transition("withdraw", 2, 0, "accept")
		self.assertTrue(self.transition("withdraw", 2, 2, "accept"))

	def test_concurrent_different_actions_cannot_overwrite_each_other(self):
		with self.assertRaises(frappe.TimestampMismatchError):
			self.transition("withdraw", 1, 0, "accept")
		self.assertFalse(self.transition("accept", 1, 1, "accept"))

	def test_invalid_action_or_revision_cannot_create_history(self):
		for expected, action in ((-1, "accept"), ("0x0", "accept"), (True, "accept"), (0, "approve")):
			with self.subTest(expected=expected, action=action), self.assertRaises(frappe.ValidationError):
				self.transition(None, 0, expected, action)

	def test_impersonated_session_cannot_decide(self):
		from dinext_common.infosec import privacy_consent

		session = frappe._dict(user="subject@example.test", data={"impersonated_by": "manager@example.test"})
		with _patch_local("session", session), self.assertRaises(frappe.PermissionError):
			privacy_consent.require_subject()


class TestFirstVisit(unittest.TestCase):
	def test_notice_redirects_only_html_navigation_and_can_be_dismissed(self):
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request, Response
		from dinext_common.infosec import privacy_consent

		for user_type, path, content_type, status, destination in (
			("Website User", "/me", "text/html", 303, "/privacy-consents"),
			("Website User", "/privacy-consents", "text/html", 200, None),
			("Website User", "/personal-data-downloads", "text/html", 200, None),
			("Website User", "/request-data/new", "text/html", 200, None),
			("System User", "/app", "text/html", 200, None),
			("System User", "/app/user-profile", "text/html", 200, None),
			("System User", "/app/my-personal-data", "text/html", 200, None),
			("System User", "/me", "text/html", 200, None),
			("System User", "/api/method/ping", "application/json", 200, None),
			("Website User", "/assets/script.js", "text/javascript", 200, None),
		):
			with self.subTest(path=path, user_type=user_type):
				request = Request(EnvironBuilder(path=path, headers={"Cookie": "dinext_consent_notice=1"}).get_environ())
				response = Response("page", mimetype=content_type)
				with (
					_patch_local("session", frappe._dict(user="subject@example.test")),
					patch.object(frappe, "get_cached_value", return_value=user_type),
				):
					privacy_consent.after_request(request, response)
				self.assertEqual(response.status_code, status)
				if destination:
					self.assertEqual(response.headers["Location"], destination)
					self.assertEqual(response.data, b"")
				else:
					self.assertNotIn("Location", response.headers)
					self.assertEqual(response.data, b"page")
				if destination or path == "/privacy-consents" or (
					user_type == "System User" and content_type == "text/html"
				):
					self.assertIn("Max-Age=0", response.headers["Set-Cookie"])
				if destination or path == "/privacy-consents":
					self.assertTrue(response.cache_control.no_store)

	def test_first_protected_website_visit_opens_terms_after_audited_denial(self):
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request, Response
		from dinext_common.infosec import privacy_consent

		request = Request(EnvironBuilder(path="/me", headers={
			"Cookie": "dinext_consent_notice=1", "Accept": "text/html",
		}).get_environ())
		response = Response("consent required", status=403, mimetype="text/html")
		with (
			_patch_local("session", frappe._dict(user="subject")),
			_patch_local("privacy_consent_denied", True),
			_patch_local("privacy_matches", ["me"]),
			patch.object(frappe, "get_cached_value", return_value="Website User"),
		):
			privacy_consent.after_request(request, response)
		self.assertEqual(response.status_code, 303)
		self.assertEqual(response.headers["Location"], "/privacy-consents")

	def test_desk_notice_is_kept_until_the_summary_instead_of_redirecting(self):
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request, Response
		from dinext_common.infosec import privacy_consent

		request = Request(EnvironBuilder(path="/app/user-profile", headers={
			"Cookie": f"{privacy_consent.NOTICE_COOKIE}={privacy_consent.DESK_NOTICE}",
		}).get_environ())
		response = Response("Desk", mimetype="text/html")
		privacy_consent.after_request(request, response)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data, b"Desk")
		self.assertNotIn("Location", response.headers)
		self.assertNotIn("Set-Cookie", response.headers)


class TestConsentSite(unittest.TestCase):
	def setUp(self):
		from uuid import uuid4

		from dinext_common.infosec import privacy_consent as consent

		if not getattr(frappe.local, "site", None):
			self.skipTest("Requires the Frappe site")
		self.consent = consent
		self.prefix = "consent-" + uuid4().hex[:12]
		self.addCleanup(frappe.set_user, frappe.session.user)
		frappe.set_user("Administrator")
		frappe.db.savepoint("synthetic_consent_test")
		self.addCleanup(frappe.db.rollback, save_point="synthetic_consent_test")
		self.enterContext(patch.object(consent.privacy_settings, "resources_enabled", return_value=True))
		self.manager = self.new_user("manager", roles=["Information Security Policy Manager"])
		self.subject = self.new_user("subject")
		frappe.set_user(self.manager)
		source = frappe.get_doc({
			"doctype": "Personal Data Source", "source_title": self.prefix, "source_doctype": "User",
			"relation_type": "User record", "allowed_fields": [{"source_field": "first_name"}],
		}).insert()
		self.resource = frappe.get_doc({
			"doctype": "Privacy Resource", "resource_key": self.prefix, "enabled": 1,
			"protect_native": 0, "personal_data_source": source.name, "website_route": "/" + self.prefix,
			"operation": "read",
		}).insert().name
		self.policy = self.new_policy("first")
		self.version = self.publish(self.policy)
		frappe.set_user(self.subject)

	def new_user(self, tag, *, roles=()):
		return frappe.get_doc({
			"doctype": "User", "email": f"{self.prefix}-{tag}@example.invalid",
			"first_name": "Synthetic consent", "send_welcome_email": 0,
			"roles": [{"role": role} for role in roles],
		}).insert().name

	def new_policy(self, tag):
		return frappe.get_doc({"doctype": self.consent.POLICY, "policy_key": self.prefix + "-" + tag}).insert().name

	def publish(self, policy, role="All", text="Synthetic terms"):
		return frappe.get_doc({
			"doctype": self.consent.VERSION, "policy": policy, "purpose": self.prefix, "terms": text,
			"audience": [{"role": role}], "resources": [{"resource": self.resource}],
		}).insert().submit().name

	def test_every_current_policy_is_required_and_history_survives_republication(self):
		frappe.set_user(self.manager)
		second = self.new_policy("second")
		second_version = self.publish(second)
		excluded = self.new_policy("outside-audience")
		self.publish(excluded, role="Information Security Policy Manager")
		frappe.set_user(self.subject)
		with self.assertRaises(frappe.PermissionError):
			self.consent.enforce_consent(self.resource)
		self.consent.set_decision(self.policy, self.version, "accept", 0)
		with self.assertRaises(frappe.PermissionError):
			self.consent.enforce_consent(self.resource)
		self.consent.set_decision(second, second_version, "accept", 0)
		self.consent.enforce_consent(self.resource)
		frappe.set_user(self.manager)
		new_version = self.publish(self.policy, text="Revised terms")
		frappe.set_user(self.subject)
		with self.assertRaises(frappe.PermissionError):
			self.consent.enforce_consent(self.resource)
		with self.assertRaises(frappe.TimestampMismatchError):
			self.consent.set_decision(self.policy, self.version, "accept", 1)
		self.consent.set_decision(self.policy, new_version, "accept", 0)
		self.consent.enforce_consent(self.resource)
		self.assertEqual(frappe.db.count(self.consent.DECISION, {"version": self.version}), 1)

	def test_decisions_bind_to_subject_and_replay_cannot_undo_withdrawal(self):
		from dinext_common.infosec import privacy_events

		self.consent.set_decision(self.policy, self.version, "accept", 0)
		self.consent.set_decision(self.policy, self.version, "accept", 0)
		with patch.object(privacy_events, "record_consent", side_effect=RuntimeError("audit unavailable")):
			with self.assertRaises(RuntimeError):
				self.consent.set_decision(self.policy, self.version, "withdraw", 1)
		self.consent.enforce_consent(self.resource)
		self.consent.set_decision(self.policy, self.version, "withdraw", 1)
		with self.assertRaises(frappe.TimestampMismatchError):
			self.consent.set_decision(self.policy, self.version, "accept", 0)
		with self.assertRaises(frappe.PermissionError):
			self.consent.enforce_consent(self.resource)
		rows = frappe.get_all(self.consent.DECISION, filters={"version": self.version},
			fields=["name", "owner", "modified_by", "action", "revision", "subject_id"], order_by="revision")
		self.assertEqual([(r.action, r.revision) for r in rows], [("accept", 1), ("withdraw", 2)])
		self.assertEqual({r.subject_id for r in rows}, {privacy_events.opaque_reference("User", self.subject)})
		self.assertNotIn(self.subject, [item for row in rows for item in row.values()])
		frappe.set_user(self.manager)
		with self.assertRaises(frappe.PermissionError):
			self.consent.enforce_consent(self.resource)
		frappe.set_user("Administrator")
		decision = frappe.get_doc(self.consent.DECISION, rows[0].name)
		decision.action = "withdraw"
		with self.assertRaises(frappe.PermissionError):
			decision.save()
		with self.assertRaises(frappe.PermissionError):
			decision.delete()

	def test_reminder_preference_is_personal_and_bound_to_the_unaccepted_version(self):
		from frappe.auth import CookieManager
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request
		from dinext_common.infosec import personal_data

		with self.assertRaises(frappe.PermissionError):
			personal_data.set_consent_reminder(self.policy, self.version, True)

		frappe.set_user("Administrator")
		role = frappe.get_doc({"doctype": "Role", "role_name": self.prefix, "desk_access": 1}).insert().name
		desk_user = self.new_user("desk", roles=[role])
		other_desk_user = self.new_user("other-desk", roles=[role])
		frappe.set_user(self.manager)
		second_policy = self.new_policy("second")
		self.publish(second_policy)
		other_policy = self.new_policy("other-audience")
		other_version = self.publish(other_policy, role="Information Security Policy Manager")
		frappe.set_user(desk_user)

		with (
			patch.object(self.consent.privacy_settings, "subject_exports_enabled", return_value=False),
			_patch_local("request", Request(EnvironBuilder(headers={
				"Cookie": f"{self.consent.NOTICE_COOKIE}={self.consent.DESK_NOTICE}",
			}).get_environ())),
			_patch_local("cookie_manager", CookieManager()),
		):
			def reminders():
				return {row.policy for row in personal_data.get_summary(reminder_only=True)["consents"]}

			def preferences():
				return {row.policy: row.reminder_suppressed for row in personal_data.get_summary()["consents"]}

			self.assertEqual(reminders(), {self.policy, second_policy})
			self.assertIn(self.consent.NOTICE_COOKIE, frappe.local.cookie_manager.to_delete)
			for _ in range(2):
				personal_data.set_consent_reminder(self.policy, self.version, True)
			self.assertEqual(reminders(), {second_policy})
			self.assertEqual(preferences(), {self.policy: True, second_policy: False})
			self.assertFalse(frappe.db.exists(self.consent.DECISION, {"version": self.version}))
			with self.assertRaises(frappe.PermissionError):
				self.consent.enforce_consent(self.resource)
			with self.assertRaises(frappe.PermissionError):
				personal_data.set_consent_reminder(other_policy, other_version, True)
			with patch.object(self.consent, "impersonated", return_value=True), self.assertRaises(frappe.PermissionError):
				personal_data.set_consent_reminder(self.policy, self.version, True)

			frappe.set_user(other_desk_user)
			self.assertEqual(reminders(), {self.policy, second_policy})
			frappe.set_user(desk_user)
			personal_data.set_consent_reminder(self.policy, self.version, False)
			self.assertEqual(reminders(), {self.policy, second_policy})
			personal_data.set_consent_reminder(self.policy, self.version, True)

			frappe.set_user(self.manager)
			next_version = self.publish(self.policy, text="Synthetic revised terms")
			frappe.set_user(desk_user)
			self.assertEqual(reminders(), {self.policy, second_policy})
			with self.assertRaises(frappe.TimestampMismatchError):
				personal_data.set_consent_reminder(self.policy, self.version, True)
			self.consent.set_decision(self.policy, next_version, "accept", 0)
			with self.assertRaises(frappe.TimestampMismatchError):
				personal_data.set_consent_reminder(self.policy, next_version, True)
			self.assertEqual(reminders(), {second_policy})

	def test_desk_history_is_private_and_keeps_original_terms_after_republication(self):
		from dinext_common.infosec import personal_data

		self.consent.set_decision(self.policy, self.version, "accept", 0)
		foreign_id = frappe.db.get_value(self.consent.DECISION, {"version": self.version}, "name")
		frappe.set_user("Administrator")
		role = frappe.get_doc({"doctype": "Role", "role_name": self.prefix + "-desk", "desk_access": 1}).insert().name
		desk = self.new_user("desk", roles=[role])
		frappe.set_user(desk)
		self.consent.set_decision(self.policy, self.version, "accept", 0)
		self.consent.set_decision(self.policy, self.version, "withdraw", 1)
		frappe.set_user(self.manager)
		self.publish(self.policy, role="Information Security Policy Manager", text="Revised terms")
		frappe.set_user(desk)
		with patch.object(personal_data, "HISTORY_PAGE_SIZE", 1):
			first = personal_data.get_consent_history()
			second = personal_data.get_consent_history(first["next_cursor"])
		self.assertEqual([row.action for row in first["rows"] + second["rows"]], ["withdraw", "accept"])
		self.assertIsNone(second["next_cursor"])
		self.assertEqual(personal_data.get_consent_terms(second["rows"][0].name).terms, "Synthetic terms")
		for malformed in ("{}", {"creation": "0000-00-00", "name": "cursor"}, {"creation": "2026-12-06T12:00+00:00", "name": "cursor"}):
			with self.subTest(cursor=malformed), self.assertRaises(frappe.ValidationError):
				personal_data.get_consent_history(malformed)
		with self.assertRaises(frappe.PermissionError):
			personal_data.get_consent_terms(foreign_id)
		frappe.set_user(self.subject)
		with self.assertRaises(frappe.PermissionError):
			personal_data.get_consent_history()

	def test_submit_freezes_role_resource_and_terms(self):
		frappe.set_user(self.manager)
		published = frappe.get_doc(self.consent.VERSION, self.version)
		published.terms = "Changed"
		with self.assertRaises(frappe.PermissionError):
			published.save()
		self.assertEqual(frappe.db.get_value(self.consent.VERSION, self.version, "terms"), "Synthetic terms")
		draft = frappe.get_doc({
			"doctype": self.consent.VERSION, "policy": self.policy, "purpose": self.prefix, "terms": "Other",
			"resources": [{"resource": self.resource}], "audience": [{"role": "All"}],
		}).insert()
		draft.audience[0].name = published.audience[0].name
		with self.assertRaises(frappe.PermissionError):
			draft.save()

	def test_policy_manager_cannot_edit_saved_policy(self):
		frappe.set_user(self.manager)
		policy = frappe.get_doc(self.consent.POLICY, self.policy)
		policy.revision = 10
		with self.assertRaises(frappe.PermissionError):
			policy.save()
		self.assertEqual(frappe.db.get_value(self.consent.POLICY, self.policy, "revision"), 1)
