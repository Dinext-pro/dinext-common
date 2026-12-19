from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.portal import employee_events as events


class TestPortalEvents(FrappeTestCase):
	def test_policy_selection_keeps_the_existing_policy_permission(self):
		config = frappe.get_single(events.SETTINGS)
		config.birthday_days = config.anniversary_days = 30
		config.birthday_enabled = config.anniversary_enabled = 0
		config.birthday_policy = "synthetic-policy"
		with patch.object(frappe, "has_permission", return_value=False) as allowed:
			with self.assertRaises(frappe.PermissionError):
				config.validate()
			allowed.assert_called_once_with("Privacy Consent Policy", "select", doc=config.birthday_policy)
			# An unrelated change to the period keeps the administrator's previous choice.
			config._doc_before_save = frappe._dict(birthday_policy=config.birthday_policy)
			config.anniversary_days = 45
			config.validate()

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
		settings = frappe._dict(
			birthday_roles=[frappe._dict(role="Employee")], birthday_days=2,
			birthday_policy="birthday", birthday_enabled=0,
			anniversary_enabled=1, anniversary_roles=[frappe._dict(role="Employee")], anniversary_days=2,
		)
		person = frappe._dict(employee="A", name="Visible name")
		row = frappe._dict(name="A", date_of_birth=date(1999, 1, 1), user_id="reader", date_of_joining=None)
		with (
			patch.object(frappe, "get_single", return_value=settings),
			patch.object(frappe, "get_roles", return_value=["Employee"]),
			patch.object(events.privacy_consent, "resources_enabled", return_value=True),
			patch.object(events, "organization_records", return_value=[person]),
			patch.object(events, "consented", return_value=True) as consent,
			patch.object(frappe, "get_all", return_value=[row]) as read,
		):
			self.assertIsNone(events.events("birthday", day))
			settings.birthday_enabled = 1
			self.assertEqual(events.events("birthday", day), {"items": [{"name": "Visible name", "day": 1, "month": 1}]})
			self.assertEqual(read.call_args.kwargs["filters"], {"status": "Active", "name": ["in", ["A"]]})
			consent.return_value = False
			self.assertEqual(events.events("birthday", day)["items"], [])
			self.assertEqual(events.events("anniversary", day)["items"], [])
			row.date_of_joining = date(2020, 1, 2)
			self.assertEqual(events.events("anniversary", day)["items"], [])
			row.date_of_joining = date(2020, 12, 31)
			self.assertEqual(events.events("anniversary", day)["items"][0]["day"], 31)
			settings.anniversary_roles = []
			self.assertIsNone(events.events("anniversary", day))
