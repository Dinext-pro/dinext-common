from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import frappe

from dinext_common.infosec import events


class PrivacyCoreTestCase(TestCase):
	def setUp(self):
		translate = patch("frappe.translate.get_all_translations", return_value={})
		translate.start()
		self.addCleanup(translate.stop)
		if not hasattr(frappe.local, "flags"):
			frappe.local.flags = frappe._dict()
			self.addCleanup(delattr, frappe.local, "flags")


class TestPrivacyEvents(PrivacyCoreTestCase):
	def test_warmed_request_uses_one_rule_lookup_without_loading_the_settings_document(self):
		from types import SimpleNamespace

		from dinext_common.infosec import privacy_access, privacy_settings

		request = SimpleNamespace(path="/api/method/ping", method="GET")
		cache = Mock()
		cache.get_value.return_value = []
		with patch.object(frappe, "cache", cache), patch.object(privacy_settings, "resources_enabled") as enabled:
			self.assertEqual(privacy_access._matches(request), [])
			cache.get_value.assert_called_once()
			enabled.assert_not_called()

	def test_access_schema_accepts_field_names_and_opaque_data_owner(self):
		_, allowed = events.event_definition("privacy.access")
		evidence = {
			"operation": "read",
			"channel": "website",
			"relation": "foreign",
			"fields": ["department"],
			"categories": ["profile"],
			"disclosed": True,
		}
		self.assertEqual(events.clean_details(evidence, allowed), evidence)
		identifier = "30f30907-1bb4-4766-a48b-ddb775752f02"
		context = {"result_code": "success", "data_owner_id": identifier}
		self.assertEqual(events.validate_event_context(events.SCHEMA_VERSION, context), context)
		for invalid_fields in (["sample@example.test"], {"department": "value"}, ["a"] * 65):
			with self.assertRaises(frappe.ValidationError):
				events.clean_details(evidence | {"fields": invalid_fields}, allowed)

	def test_only_confirmed_disclosure_is_indexed(self):
		from dinext_common.infosec.privacy_events import is_disclosure

		for kind, outcome, disclosed, result in (
			("privacy.access", "success", True, True),
			("privacy.access", "success", False, False),
			("privacy.access", "denied", True, False),
			("privacy.export", "success", True, True),
			("privacy.export", "success", False, False),
			("object.access", "success", True, False),
		):
			event = frappe._dict(kind=kind, outcome=outcome, details={"disclosed": disclosed})
			with self.subTest(kind=kind, outcome=outcome, disclosed=disclosed):
				self.assertEqual(is_disclosure(event), result)


class TestRoleConflicts(PrivacyCoreTestCase):
	def test_reverse_duplicate_and_non_assignable_roles_are_rejected(self):
		from dinext_common.infosec.role_conflicts import normalized_pairs

		with (
			patch("frappe._", side_effect=lambda message: message),
			patch("frappe.throw", side_effect=frappe.ValidationError),
		):
			self.assertEqual(normalized_pairs([("Review Records", "Publish Records")]),
				(("Publish Records", "Review Records"),))
			for pairs in (
				[("Edit Records", "Review Records"), ("Review Records", "Edit Records")],
				[("Edit Records", "Edit Records")],
				[("All", "Edit Records")],
			):
				with self.subTest(pairs=pairs), self.assertRaises(frappe.ValidationError):
					normalized_pairs(pairs)

	def test_assignment_validates_the_effective_set(self):
		from dinext_common.infosec.role_conflicts import validate_membership

		role_a, role_b = "Edit Records", "Review Records"
		doc = frappe._dict(doctype="User", name="subject@example.test", roles=[
			frappe._dict(role=role_a), frappe._dict(role=role_b),
		])
		with (
			patch("frappe._", side_effect=lambda message: message),
			patch("frappe.throw", side_effect=frappe.ValidationError),
			patch("dinext_common.infosec.role_conflicts.active_pairs", return_value=((role_a, role_b),)),
			patch("dinext_common.infosec.role_conflicts._observe_denial") as denied,
		):
			with self.assertRaises(frappe.ValidationError):
				validate_membership(doc)
			denied.assert_called_once_with(doc, (role_a, role_b))
			doc.roles.pop(0)
			validate_membership(doc)


class TestPrivacyMetrics(PrivacyCoreTestCase):
	def test_site_calendar_uses_exclusive_utc_upper_date(self):
		from dinext_common.infosec.privacy_metrics import period

		with patch("dinext_common.infosec.privacy_metrics.get_system_timezone", return_value="Europe/Berlin"):
			lower, upper = period("2026-03-29", "2026-03-29")
		self.assertEqual(lower, datetime(2026, 3, 28, 23, tzinfo=timezone.utc))
		self.assertEqual(upper, datetime(2026, 3, 29, 22, tzinfo=timezone.utc))

	def test_pending_mfa_does_not_count_as_a_completed_attempt(self):
		from dinext_common.infosec.privacy_metrics import authentication_totals

		self.assertEqual(authentication_totals({"success": 2, "denied": 1, "failure": 1, "pending": 1}), {
			"login_attempts": 4, "login_failures": 2, "login_denials": 1, "login_errors": 1,
		})

	def test_aggregate_exports_require_export_and_current_stream_grant(self):
		from dinext_common.infosec.privacy_metrics import export_security_metrics

		filters = {"from_date": "2026-11-01", "to_date": "2026-11-02"}
		collect = Mock(return_value={"login_attempts": 7})
		with (
			patch("dinext_common.infosec.privacy_metrics.authorize", side_effect=frappe.PermissionError) as check,
			patch("dinext_common.infosec.privacy_metrics.summarize", collect),
			self.assertRaises(frappe.PermissionError),
		):
			export_security_metrics(filters)
		check.assert_called_once_with("export", target_type="Report", target_name="Information Security Metrics",
			stream="application")
		collect.assert_not_called()


class TestPrivacyCoreOnSite(PrivacyCoreTestCase):
	def setUp(self):
		if not getattr(frappe.local, "db", None):
			self.skipTest("Requires the Frappe site")
		super().setUp()
		frappe.db.savepoint("privacy_core_test")
		self.addCleanup(frappe.set_user, frappe.session.user)
		self.addCleanup(frappe.db.rollback, save_point="privacy_core_test")
		frappe.set_user("Administrator")
		self.tag = uuid4().hex[:9]

	def user(self, label, roles):
		return frappe.get_doc({
			"doctype": "User", "email": f"{self.tag}.{label}@privacy-tests.invalid", "first_name": "Synthetic privacy",
			"send_welcome_email": 0, "roles": [{"role": role} for role in roles],
		}).insert()

	def test_conflict_activation_native_profile_and_atomic_directory_replacement(self):
		from dinext_common.infosec.settings import POLICY_ROLE, SETTINGS

		first, second = [f"Privacy {self.tag} {item}" for item in ("Author", "Reviewer")]
		for role in (first, second):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert()
		manager = self.user("manager", [POLICY_ROLE])
		subject = self.user("subject", [first, second])
		frappe.set_user(manager.name)
		settings = frappe.get_single(SETTINGS)
		settings.append("incompatible_roles", {"first_role": first, "second_role": second})
		with self.assertRaises(frappe.ValidationError):
			settings.save()
		frappe.set_user("Administrator")
		subject.remove_roles(second)
		frappe.set_user(manager.name)
		settings = frappe.get_single(SETTINGS)
		settings.append("incompatible_roles", {"first_role": first, "second_role": second})
		settings.save()
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			subject.add_roles(second)
		subject.reload()
		profile = frappe.get_doc({"doctype": "Role Profile", "role_profile": f"Privacy {self.tag}",
			"roles": [{"role": first}, {"role": second}]})
		with self.assertRaises(frappe.ValidationError):
			profile.insert()
		ldap = frappe.get_doc({"doctype": "LDAP Settings", "default_user_type": "System User",
			"ldap_groups": [{"ldap_group": "Authors", "erpnext_role": first},
				{"ldap_group": "Reviewers", "erpnext_role": second}]})
		unrelated = {row.role for row in subject.roles} - {first, second}
		ldap.sync_roles(subject, ["reviewers"])
		self.assertSetEqual({row.role for row in subject.reload().roles}, unrelated | {second})
		with self.assertRaises(frappe.ValidationError):
			ldap.create_or_update_user({"email": subject.name}, ["authors", "reviewers"])
		self.assertSetEqual({row.role for row in subject.reload().roles}, unrelated | {second})

	def test_metrics_native_report_and_exports_agree_for_published_events(self):
		from openpyxl import load_workbook

		from dinext_common.infosec import journal, privacy_metrics
		from dinext_common.infosec.recorder import make_event
		from dinext_common.infosec.settings import AUDITOR_ROLE, EXPORT_ROLE

		day = date(2071, 6, 17).isoformat()
		at = privacy_metrics.period(day, day)[0] + timedelta(hours=1)
		generation = journal.generation_state("application", lock=True)
		for index, (kind, outcome, disclosed) in enumerate((
			("session.login", "success", False), ("session.login", "success", False),
			("session.login", "denied", False), ("session.login", "failure", False),
			("session.second_factor", "pending", False), ("privacy.access", "success", True),
			("privacy.access", "success", True), ("privacy.access", "denied", False),
			("privacy.export", "success", True), ("privacy.export", "success", False),
		), generation["event_count"] + 1):
			details = {"disclosed": disclosed} if kind.startswith("privacy.") else {}
			event = make_event(kind, outcome, actor="System", occurred_at=at, details=details, target_name=self.tag)
			journal.publish(event, generation["name"], index)
		journal.accept(make_event("session.login", "success", actor="System", occurred_at=at))
		json_filters = {"from_date": day, "to_date": day}
		auditor = self.user("auditor", [AUDITOR_ROLE])
		exporter = self.user("exporter", [AUDITOR_ROLE, EXPORT_ROLE])
		frappe.set_user(auditor.name)
		_, data, _ = privacy_metrics.execute(json_filters)
		expected = [4, 2, 1, 1, 3, 1, 0]
		self.assertEqual([row["total"] for row in data], expected)
		with self.assertRaises(frappe.PermissionError):
			privacy_metrics.export_security_metrics(json_filters)
		frappe.set_user(exporter.name)
		aggregate = privacy_metrics.export_security_metrics(json_filters)
		self.assertEqual(
			[aggregate[key] for key in ("login_attempts", "login_failures", "login_denials", "login_errors",
				"personal_data_accesses", "pending_events", "quarantined_events")], expected,
		)
		frappe.local.response = frappe._dict()
		privacy_metrics.download_security_metrics(json_filters)
		with BytesIO(frappe.local.response.filecontent) as contents:
			workbook = load_workbook(contents)
			self.assertEqual([row[1] for row in workbook.worksheets[0].values][5:], expected)
