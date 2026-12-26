from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.install import check_portal_upgrade


class TestPortalHandover(FrappeTestCase):
	def test_unowned_legacy_module_blocks_orphan_cleanup(self):
		with patch.object(frappe.db, "get_value", return_value="dinext_common"), self.assertRaises(frappe.ValidationError):
			check_portal_upgrade()

	def test_site_without_portal_can_migrate(self):
		with patch.object(frappe.db, "get_value", return_value=None):
			check_portal_upgrade()

	def test_transferred_module_needs_installed_portal(self):
		with (
			patch.object(frappe.db, "get_value", return_value="dinext_portal"),
			patch.object(frappe, "get_installed_apps", return_value=["dinext_common"]) as apps,
		):
			with self.assertRaises(frappe.ValidationError):
				check_portal_upgrade()
			apps.return_value.append("dinext_portal")
			check_portal_upgrade()
