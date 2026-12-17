from datetime import date
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.portal import attendance as stats


class TestDeskAttendance(FrappeTestCase):
	def test_disabled_unselected_and_denied_are_not_visits(self):
		config = frappe._dict(enabled=0, workspaces=[frappe._dict(workspace="Dinext")])
		with (
			patch.object(stats, "settings", return_value=config),
			patch.object(stats, "visible_pages", return_value={}),
			patch.object(stats, "document_reference") as identity,
		):
			stats.record_visit("Dinext", str(uuid4()))
			config.enabled = 1
			stats.record_visit("Settings", str(uuid4()))
			with self.assertRaises(frappe.PermissionError):
				stats.record_visit("Dinext", str(uuid4()))
			identity.assert_not_called()

	def test_administrative_data_is_private(self):
		original = frappe.session.user
		try:
			frappe.session.user = "viewer@example.invalid"
			for role in ("Workspace Manager", "Employee", "Guest"):
				with patch.object(frappe, "get_roles", return_value=[role]):
					for method in (stats.attendance, stats.popularity, stats.status_card, stats.week_card, stats.today_card):
						with self.assertRaises(frappe.PermissionError):
							method()
		finally:
			frappe.session.user = original

	def test_server_buckets_deduplication_and_distinct_visitors(self):
		# Transaction-local synthetic records only. Never enable collection on the site.
		start, end = date(2094, 12, 29), date(2095, 1, 4)
		page = frappe._dict(name="Dinext", public=1, is_hidden=0)
		config = frappe._dict(enabled=1, workspaces=[frappe._dict(workspace=page.name)])
		visitor_a, visitor_b = str(uuid4()), str(uuid4())
		with (
			patch.object(stats, "settings", return_value=config),
			patch.object(stats, "visible_pages", return_value={}),
			patch.object(stats, "allowed_page", return_value=page),
			patch.object(stats, "document_reference", return_value=visitor_a) as identity,
			patch.object(stats, "today", return_value=start) as day,
		):
			token = str(uuid4())
			stats.record_visit(page.name, token)
			stats.record_visit(page.name, token)
			stats.record_visit(page.name, str(uuid4()))
			identity.return_value = visitor_b
			stats.record_visit(page.name, str(uuid4()))
			identity.return_value = visitor_a
			day.return_value = date(2094, 12, 30)
			stats.record_visit(page.name, str(uuid4()))
			stats.record_visit(page.name, token)
			self.assertEqual(stats.today_card()["value"], 1)
			day.return_value = end
			self.assertEqual(stats.week_card()["value"], 2)
			filters = {"from_date": start, "to_date": end}
			_, rows, _, _, summary = stats.attendance(filters)
			self.assertEqual([row["visitors"] for row in rows], [2, 1, 0, 0, 0, 0, 0])
			self.assertEqual([row["visits"] for row in rows], [3, 1, 0, 0, 0, 0, 0])
			self.assertEqual(summary[0]["value"], 2)
			result = stats.popularity(filters)[1]
			self.assertEqual([(row["visits"], row["visitors"]) for row in result], [(4, 2)])
			config.enabled = 0
			stats.record_visit(page.name, str(uuid4()))
			self.assertEqual(stats.today_card()["value"], 0)
			self.assertTrue(stats.attendance(filters)[2])
