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

	def test_cached_cabinet_imports_follow_the_active_site(self):
		from dinext_common.portal.cabinets import data, registry, widgets

		with (
			patch.object(frappe, "get_installed_apps", return_value=["dinext_common"]) as apps,
			patch.object(frappe, "get_module") as load,
		):
			self.assertEqual(getattr(registry, "INSIGHTS_VERSION", 0), 0)
			load.assert_not_called()
			apps.return_value.append("dinext_portal")
			self.assertIs(registry.field, load.return_value.registry.field)
			self.assertIs(data.read, load.return_value.data.read)
			self.assertIs(widgets.team, load.return_value.widgets.team)
			load.assert_called_with("dinext_portal.integrations")
			apps.return_value.remove("dinext_portal")
			self.assertFalse(hasattr(registry, "field"))
			self.assertFalse(hasattr(data, "read"))
			self.assertFalse(hasattr(widgets, "team"))

	def test_shared_search_imports_do_not_require_portal(self):
		from dinext_common.desk_search import language, search_settings
		from dinext_common.portal import search_settings as old_settings
		from dinext_common.portal.language import SearchQuery, excerpt, indexed_terms

		self.assertIs(old_settings.settings, search_settings.settings)
		self.assertEqual(old_settings.SETTINGS, search_settings.SETTINGS)
		self.assertIs(old_settings.language, search_settings.language)
		self.assertIs(SearchQuery, language.SearchQuery)
		self.assertIs(excerpt, language.excerpt)
		self.assertIs(indexed_terms, language.indexed_terms)
