from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase


class TestCorporatePortalSettings(FrappeTestCase):
	def test_workspace_and_settings_navigation_share_the_registered_target(self):
		from dinext_common.portal.settings_workspace import PORTAL, provider

		definition = provider()
		workspace = definition["pages"][PORTAL]["workspace"]
		self.assertEqual(workspace["parent_page"], "Settings")
		self.assertEqual({entry["role"] for entry in workspace["roles"]}, {"System Manager", "Workspace Manager"})
		self.assertEqual(definition["sources"]["Settings"]["items"][0]["target"], PORTAL)

	def test_optional_cards_and_metrics_follow_access(self):
		from dinext_common.portal.settings_workspace import CHART_KIND, controls, provider, sections

		with patch.object(frappe.db, "exists", return_value=False):
			self.assertFalse(any(row["section"] == "Analytics" for row in sections()))
			self.assertEqual(controls(), [])
		with patch.object(frappe.db, "exists", return_value=True), patch.object(frappe, "get_roles", return_value=["Employee"]):
			self.assertEqual(controls(), [])
			self.assertNotIn(CHART_KIND, provider()["types"])
			self.assertTrue(all(row["description"] for row in sections()))
			self.assertFalse({"Employee Events", "Reports"}.intersection(row["section"] for row in sections()))
			for row in sections():
				if row["section"] == "Analytics":
					self.assertEqual(row["required_role"], "System Manager")

	def test_analytics_keeps_descriptions_and_ships_one_widget_per_report(self):
		from dinext_common.portal.settings_workspace import CHART_KIND, PORTAL, provider

		with (
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(frappe, "get_roles", return_value=["System Manager", "Workspace Manager"]),
		):
			page = provider()["pages"][PORTAL]
		widgets = page["widgets"]
		self.assertTrue(all(row["description"] for row in widgets))
		self.assertEqual(len({row["parent"] for row in widgets}), 1)
		self.assertEqual(
			[row["id"] for row in widgets if row["kind"] == CHART_KIND],
			["portal-chart-desk_attendance", "portal-chart-workspace_popularity"],
		)
		self.assertNotIn("portal-cabinet-editors", {row["id"] for row in widgets})

	def test_report_charts_check_access_before_using_the_standard_report(self):
		from dinext_common.portal import settings_workspace

		report = frappe._dict(
			module="Dinext Portal", ref_doctype="Desk Workspace Visit",
			is_standard="Yes", report_type="Script Report",
		)
		chart = {"type": "line", "data": {"labels": ["Today"], "datasets": []}}
		route = "/app/query-report/desk-attendance"
		config = {"report": "Desk Attendance"}
		with (
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(frappe, "get_cached_doc", return_value=report),
			patch.object(frappe, "get_roles", return_value=["Workspace Manager"]) as roles,
			patch.object(settings_workspace.HubAccess, "card_route", return_value=None) as access,
			patch.object(settings_workspace, "run", return_value={"chart": chart, "result": [{"private": 1}]}) as run,
		):
			load = settings_workspace.load_chart
			self.assertIsNone(load(settings_workspace.PORTAL, config))
			access.assert_not_called()
			roles.return_value = ["System Manager"]
			self.assertIsNone(load(settings_workspace.PORTAL, config))
			run.assert_not_called()
			access.return_value = route
			self.assertIsNone(load(settings_workspace.PORTAL, {"report": "Another report"}))
			report.is_standard = "No"
			self.assertIsNone(load(settings_workspace.PORTAL, config))
			run.assert_not_called()
			report.is_standard = "Yes"
			self.assertEqual(
				load(settings_workspace.PORTAL, config),
				{"chart": chart, "report_route": route},
			)
			run.assert_called_once_with("Desk Attendance", filters={}, ignore_prepared_report=True, are_default_filters=False)
