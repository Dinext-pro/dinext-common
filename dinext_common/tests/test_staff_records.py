from unittest import TestCase
from unittest.mock import patch

import frappe

from dinext_common.portal.staff_migration import _retarget_dashboard, _reviewed_recipient_sources
from dinext_common.portal import staff_records as staff


class TestStandardStaffRecords(TestCase):
	def setUp(self):
		self.config = {
			"roles": {
				"leave": [
					{"role": "Fixture HR", "read": 1, "write": 1, "submit": 1},
					{"role": "Fixture Lead", "read": 1, "write": 1, "create": 1, "if_owner": 1},
				],
				"directory": [{"role": "Fixture Staff", "read": 1, "print": 1}],
				"certificate": [{"role": "Fixture Staff", "read": 1, "if_owner": 1}],
			},
			"enabled": True,
		}

	def row(self, *, owner="fixture-owner", **values):
		return frappe._dict(name="staff-fixture", owner=owner, **{staff.DATA: frappe.as_json(values)})

	@patch.object(staff, "get_user_permissions", return_value={})
	@patch.object(frappe, "get_system_settings", return_value=False)
	@patch.object(frappe.share, "get_shared", return_value=[])
	@patch.object(frappe, "get_roles", return_value=["Fixture Lead"])
	def test_leave_owner_scope_and_confirmed_period(self, *_):
		planned = self.row(employee="SYNTHETIC-EMPLOYEE")
		self.assertTrue(staff.allowed("leave", "write", doc=planned,
									  user="fixture-owner", config=self.config))
		self.assertFalse(staff.allowed("leave", "read", doc=planned,
									   user="fixture-other", config=self.config))
		approved = self.row(employee="SYNTHETIC-EMPLOYEE", docstatus=1)
		self.assertFalse(staff.allowed("leave", "write", doc=approved,
									   user="fixture-owner", config=self.config))

	@patch.object(frappe.share, "get_shared", return_value=["staff-fixture"])
	@patch.object(frappe, "get_roles", return_value=["Fixture Staff"])
	def test_certificate_sharing_resolves_at_the_certificate(self, _roles, shares):
		doc = self.row(employee="SYNTHETIC-EMPLOYEE")
		self.assertTrue(staff.allowed("certificate", "read", doc=doc,
									  user="fixture-recipient", config=self.config))
		self.assertEqual(shares.call_args.args[:2], ("Document", "fixture-recipient"))
		self.assertEqual(shares.call_args.kwargs["rights"], ["read"])
		self.assertFalse(staff.allowed("certificate", "export", doc=doc,
									   user="fixture-recipient", config=self.config))

	@patch.object(frappe, "get_system_settings", return_value=False)
	@patch.object(frappe.share, "get_shared", return_value=[])
	@patch.object(frappe, "get_roles", return_value=["Fixture HR"])
	@patch.object(staff, "get_user_permissions", return_value={
		"Employee": [{"doc": "SYNTHETIC-EMPLOYEE", "applicable_for": "Event"}],
	})
	def test_employee_restrictions_on_calendar_entries(self, *_):
		visible = self.row(employee="SYNTHETIC-EMPLOYEE")
		hidden = self.row(employee="SOMEONE-ELSE")
		self.assertTrue(staff.allowed("leave", "read", doc=visible,
									  user="fixture-reader", config=self.config))
		self.assertFalse(staff.allowed("leave", "read", doc=hidden,
									   user="fixture-reader", config=self.config))

	def test_private_inclusive_calendar_period(self):
		values = staff.native_values("leave", {
			"plan_title": "Synthetic leave",
			"from_date": "2027-02-15",
			"to_date": "2027-02-15",
			"source_leave": "SYNTHETIC-APPLICATION",
		})
		self.assertEqual(values["starts_on"], "2027-02-15 00:00:00")
		self.assertEqual(values["ends_on"], "2027-02-15 23:59:59")
		self.assertEqual(values["event_type"], "Private")
		self.assertEqual(values["reference_docname"], "SYNTHETIC-APPLICATION")
		self.assertFalse(values["send_reminder"])

	def test_cancelled_period_releases_its_live_application_link(self):
		values = staff.native_values("leave", {
			"plan_title": "Synthetic cancelled leave",
			"from_date": "2027-02-15",
			"to_date": "2027-02-15",
			"source_leave": "SYNTHETIC-APPLICATION",
			"docstatus": 2,
		})
		self.assertEqual(values["status"], "Cancelled")
		self.assertIsNone(values["reference_docname"])

	def test_ordinary_documents_are_outside_the_portal_policy(self):
		doc = frappe._dict(doctype="Event", name="ordinary-example")
		self.assertIsNone(staff.document_permission(doc, "write", "fixture-owner"))

	def test_dashboard_saved_routes_and_sources_are_retargeted(self):
		definition = {"widgets": [
			{"id": "team-plan", "target_type": "DocType", "target": "Staff Leave Plan", "view": "New"},
			{"id": "schedule", "options": '{"plan_source":"Staff Leave Plan","year":2027}'},
		]}
		_retarget_dashboard(definition)
		row, schedule = definition["widgets"]
		self.assertEqual(row["target"], "/app/staff-records/leave/new")
		self.assertEqual(row["target_type"], "URL")
		self.assertEqual(frappe.parse_json(schedule["options"]), {"plan_source": "Event", "year": 2027})

	def test_manual_historical_shares_do_not_erase_a_reviewed_sync_policy(self):
		self.assertEqual(_reviewed_recipient_sources([], ["manager", "employee"]), ["employee", "manager"])
		self.assertEqual(_reviewed_recipient_sources([["approver"]], None), ["approver"])
