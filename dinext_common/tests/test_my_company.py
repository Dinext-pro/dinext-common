from datetime import date, datetime, timedelta
from json import loads
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.dinext_dashboard import layouts, registry
from dinext_common.dinext_dashboard.composition import overlay
from dinext_common.portal import company_workspace as company
from dinext_common.portal import employee_events


class TestMyCompany(FrappeTestCase):
	def test_workspace_is_provisioned_once_with_optional_widgets_in_catalog(self):
		page = frappe.get_doc("Workspace", company.WORKSPACE)
		self.assertEqual(page.module, "Dinext Portal")
		self.assertTrue(page.public)
		registered = registry.registry()
		widgets = {row["id"]: row for row in registered.pages[page.name]["widgets"]}
		self.assertEqual(widgets["company-org-chart"]["target"], "dinext-org-chart")
		for kind in (company.UPCOMING, "portal_new_colleagues"):
			self.assertIn(kind, registered.types)
			self.assertNotIn(kind, {row["kind"] for row in widgets.values()})
		shared = {"company-news": {"title": "Shared publications"}}
		personal = {"company-org-chart": {"title": "My chart"}}
		layouts.write(page.name, layouts.PUBLIC, shared)
		layouts.write(page.name, frappe.session.user, personal)
		company.prepare_workspace()
		registry.provision()
		self.assertEqual(frappe.get_doc("Workspace", page.name).creation, page.creation)
		self.assertEqual(layouts.changes(layouts.get_layout(page.name, layouts.PUBLIC)), shared)
		self.assertEqual(layouts.changes(layouts.get_layout(page.name, frappe.session.user)), personal)

	def test_company_news_uses_responsive_defaults_and_respects_saved_limits(self):
		page = company.page()
		widgets = {row["id"]: row for row in page["widgets"]}
		feed = widgets["company-news"]
		options = loads(feed["options"])
		self.assertTrue(feed["auto_height"])
		self.assertTrue(options["show_image"] and options["show_subtitle"] and options["show_ratings"])
		self.assertFalse(options["show_all"])
		self.assertEqual((options["display_mode"], options["card_size"]), ("bento", "S"))
		chart = widgets["company-org-chart"]
		self.assertEqual(
			(feed["x"], feed["y"], feed["w"], chart["x"], chart["y"], chart["w"]), (0, 0, 8, 8, 0, 4)
		)
		upcoming = page["catalog_defaults"][company.UPCOMING]
		self.assertEqual(loads(upcoming["options"]), {"days": 30, "items": 6})
		self.assertTrue(upcoming["auto_height"])
		self.assertEqual(upcoming["border"], "line")
		self.assertNotIn("items", options)
		self.assertNotIn("limit", feed)
		for row in widgets.values():
			if row.get("parent") == company.OCCASIONS:
				self.assertTrue(row["auto_height"])
		shared = overlay(widgets, {"company-news": {"options": '{"items":3,"display_mode":"list"}'}})
		personal = overlay(shared, {"company-news": {"auto_height": False, "h": 6}})
		saved = personal["company-news"]
		self.assertEqual(loads(saved["options"]), {"items": 3, "display_mode": "list"})
		self.assertFalse(saved["auto_height"])
		self.assertEqual(saved["h"], 6)
		self.assertTrue(shared["company-news"]["auto_height"])

	def test_workspace_provisioning_leaves_an_occupied_route_alone(self):
		self.assertTrue(frappe.db.exists("Workspace", company.WORKSPACE))
		with patch.object(company, "MARKER", f"my_company_test_{frappe.generate_hash(length=12)}"):
			company.prepare_workspace()
			self.assertIsNone(frappe.db.get_default(company.MARKER))

	def test_new_colleagues_uses_recent_active_entries_in_the_authorized_directory(self):
		today = date(2026, 12, 18)
		directory = {}
		for label, offset, status in (
			("Recent", 0, "Active"),
			("Boundary", -29, "Active"),
			("Old", -30, "Active"),
			("Future", 1, "Active"),
			("Inactive", -1, "Left"),
			("Restricted", 0, "Active"),
		):
			name = frappe.generate_hash(length=12)
			frappe.get_doc(
				{
					"doctype": "Employee",
					"name": name,
					"employee_name": label,
					"status": status,
					"date_of_joining": today + timedelta(days=offset),
				}
			).db_insert()
			if label != "Restricted":
				directory[name] = frappe._dict(
					name=label, key=f"Directory {label}", title="Analyst", department="D"
				)

		org = SimpleNamespace(
			people=list(directory.values()),
			by_employee=directory,
			structural_path=lambda _person: iter([("department", "D", "Operations")]),
		)
		with (
			patch.object(employee_events, "period", return_value=30) as settings,
			patch.object(employee_events, "Organization", return_value=org),
			patch.object(employee_events, "getdate", return_value=today),
		):
			data = employee_events.new_colleagues(company.WORKSPACE, {})
			settings.assert_called_once_with({})
			self.assertEqual(
				data["items"],
				[
					{
						"name": label,
						"key": f"Directory {label}",
						"title": "Analyst",
						"department": "Operations",
					}
					for label in ("Recent", "Boundary")
				],
			)
			settings.return_value = None
			self.assertIsNone(employee_events.new_colleagues(company.WORKSPACE, {}))

	def test_calendar_filters_public_open_readable_records_and_reuses_recurrence(self):
		now = datetime(2026, 12, 18, 10)
		prefix = frappe.generate_hash(length=12)

		def event(label, day, *, category="Event", event_type="Public", status="Open", repeat=False):
			name = f"{prefix}-{label}"
			start = now.replace(hour=13) + timedelta(days=day)
			frappe.get_doc(
				{
					"doctype": "Event",
					"name": name,
					"subject": name,
					"event_category": category,
					"event_type": event_type,
					"status": status,
					"send_reminder": 0,
					"starts_on": start,
					"repeat_this_event": int(repeat),
					"repeat_on": "Daily" if repeat else None,
					"repeat_till": now.date() + timedelta(days=1) if repeat else None,
				}
			).db_insert()
			return name

		recurring = event("Recurring", -10, repeat=True)
		event("Private", 0, event_type="Private")
		event("Closed", 0, status="Closed")
		event("Other", 0, category="Meeting")
		blocked = event("Blocked", 0)
		upcoming = event("Upcoming", 2)
		event("Outside Window", 3)
		event("Past", -1)
		access = company.eligible_record
		with (
			patch.object(company, "now_datetime", return_value=now),
			patch.object(
				company,
				"eligible_record",
				side_effect=lambda *args: None if args[1] == blocked else access(*args),
			),
		):
			filters = {"event_type": "Public", "event_category": "Event", "status": "Open"}
			with patch.object(company, "get_events", wraps=company.get_events) as calendar:
				data = company.upcoming_events(company.WORKSPACE, {"category": "Event", "days": 3})
				self.assertEqual(calendar.call_args.kwargs["filters"], filters)
			self.assertEqual(data["filters"], filters)
			own = [item for item in data["items"] if item["event"].startswith(prefix)]
			self.assertEqual([item["event"] for item in own], [recurring, recurring, upcoming])
			self.assertEqual([item["start"].day for item in own], [18, 19, 20])
			self.assertIsNone(company.upcoming_events(company.WORKSPACE, {"category": "missing"}))
