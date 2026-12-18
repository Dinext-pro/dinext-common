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
		from dinext_common.portal.settings_workspace import controls, sections

		with patch.object(frappe.db, "exists", return_value=False):
			self.assertFalse(any(row["section"] == "Analytics" for row in sections()))
		with patch.object(frappe.db, "exists", return_value=True), patch.object(frappe, "get_roles", return_value=["Employee"]):
			self.assertEqual(controls(), [])
			self.assertNotIn("Employee Events", {row["section"] for row in sections()})
			for row in sections():
				if row["section"] in ("Analytics", "Reports"):
					self.assertEqual(row["required_role"], "System Manager")
