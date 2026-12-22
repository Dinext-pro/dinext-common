import json
from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.portal import employee_events as events


class TestPortalEvents(FrappeTestCase):
	def test_widget_types_offer_independent_event_fields(self):
		specs = events.widget_types()
		for kind in ("portal_birthdays", "portal_anniversaries", "portal_new_colleagues"):
			fields = {df["fieldname"]: df for df in specs[kind].get("fields", [])}
			self.assertIn("days", fields)
			self.assertEqual(fields["days"]["default"], 30)
			self.assertEqual("policy" in fields, kind == "portal_birthdays")

	def test_policy_selection_keeps_the_existing_policy_permission(self):
		previous = {"options": '{"days":30}'}
		config = {"kind": "portal_birthdays", "disabled": True, "roles": []}
		options = {"options": '{"policy":"synthetic-policy"}'}
		with (
			patch.object(frappe, "has_permission", return_value=False) as allowed,
			patch.object(events, "published_policy", return_value=True),
		):
			with self.assertRaises(frappe.PermissionError):
				events.validate_settings(previous, config, options)
			allowed.assert_called_once_with("Privacy Consent Policy", "select", doc="synthetic-policy")
			# Changing the period does not reauthorize a previously chosen policy.
			previous["options"] = options["options"]
			result = events.validate_settings(previous, config, {"options": '{"days":45}'})
			self.assertEqual(json.loads(result), {"days": 45, "policy": "synthetic-policy"})
			self.assertEqual(allowed.call_count, 1)

	def test_enabled_widgets_accept_an_empty_audience(self):
		for kind in events.KINDS:
			with self.subTest(kind=kind):
				options = {"days": 30}
				if kind == "portal_birthdays":
					options["policy"] = "synthetic-policy"
				config = {"kind": kind, "disabled": False, "roles": []}
				with (
					patch.object(events, "published_policy", return_value=True),
					patch.object(events.privacy_consent, "resources_enabled", return_value=True),
				):
					result = events.validate_settings({"options": json.dumps(options)}, config, {})
				self.assertEqual(json.loads(result), options)

	def test_enable_requires_a_valid_period(self):
		config = {"kind": "portal_anniversaries", "disabled": False, "roles": []}
		for days in (0, 367, 2.5):
			with self.assertRaises(frappe.ValidationError):
				events.validate_settings(
					{"options": "{}"}, config, {"options": json.dumps({"days": days})}
				)

	def test_enabling_birthdays_requires_a_published_policy(self):
		config = {"kind": "portal_birthdays", "disabled": False, "roles": []}
		with patch.object(events.privacy_consent, "resources_enabled", return_value=True):
			with self.assertRaisesRegex(frappe.ValidationError, "Select a published birthday consent policy"):
				events.validate_settings({"options": "{}"}, config, {})

	def test_leap_day_window_and_first_anniversary(self):
		leap = date(2000, 2, 29)
		self.assertEqual(events.next_occurrence(leap, date(2027, 2, 28)), date(2027, 2, 28))
		self.assertEqual(events.next_occurrence(leap, date(2027, 12, 31)), date(2028, 2, 29))
		self.assertEqual(events.next_occurrence(leap, leap), date(2001, 2, 28))

	def test_consent_is_current_scoped_and_revocable(self):
		term = frappe._dict(policy="birthday", action="accept")
		with (
			patch.object(frappe, "get_cached_value", return_value=1),
			patch.object(frappe.db, "count", return_value=1) as count,
			patch.object(events.privacy_consent, "personal_terms", return_value=[term]),
		):
			self.assertTrue(events.consented("reader", "birthday"))
			self.assertFalse(events.consented("reader", "other"))
			self.assertFalse(events.consented(None, "birthday"))
			count.return_value = 2
			self.assertFalse(events.consented("reader", "birthday"))
			count.return_value = 1
			term.action = "withdraw"
			self.assertFalse(events.consented("reader", "birthday"))

	def test_visible_directory_minimized_response_and_cutoff(self):
		day = date(2026, 12, 31)
		options = {"days": 2, "policy": "birthday"}
		person = frappe._dict(employee="A", name="Visible name")
		row = frappe._dict(name="A", date_of_birth=date(1999, 1, 1), user_id="reader", date_of_joining=None)
		with (
			patch.object(events, "published_policy", return_value=True),
			patch.object(events.privacy_consent, "resources_enabled", return_value=True),
			patch.object(events, "organization_records", return_value=[person]),
			patch.object(events, "consented", return_value=True) as consent,
			patch.object(frappe, "get_all", return_value=[row]) as read,
		):
			self.assertIsNone(events.events("birthday", day, {}))
			self.assertEqual(events.events("birthday", day, options), {"items": [{"name": "Visible name", "day": 1, "month": 1}]})
			self.assertEqual(read.call_args.kwargs["filters"], {"status": "Active", "name": ["in", ["A"]]})
			consent.return_value = False
			self.assertEqual(events.events("birthday", day, options)["items"], [])
			self.assertEqual(events.events("anniversary", day, options)["items"], [])
			row.date_of_joining = date(2020, 1, 2)
			self.assertEqual(events.events("anniversary", day, options)["items"], [])
			row.date_of_joining = date(2020, 12, 31)
			self.assertEqual(events.events("anniversary", day, options)["items"][0]["day"], 31)
			self.assertIsNone(events.events("anniversary", day, {"days": 367}))
