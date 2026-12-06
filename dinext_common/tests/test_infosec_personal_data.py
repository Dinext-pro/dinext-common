import unittest
from unittest.mock import patch

import frappe


def local_value(key, value):
	return patch.object(frappe.local, key, value, create=not hasattr(frappe.local, key))


class TestPersonalDataMenu(unittest.TestCase):
	def test_default_item_respects_feature_state_and_existing_configuration(self):
		from dinext_common.infosec import personal_data

		navbar = frappe.get_doc({"doctype": "Navbar Settings"})
		configured = navbar.append("settings_dropdown", {"route": "/app/my-personal-data", "item_label": "Own account data", "hidden": 1})
		other = navbar.append("settings_dropdown", {"route": "/app/user-profile", "item_label": "My Profile"})
		boot = frappe._dict(navbar_settings=frappe.get_doc({"doctype": "Navbar Settings"}))
		with (
			local_value("session", frappe._dict(user="desk@example.test")),
			patch.object(frappe, "get_cached_doc", return_value=navbar),
			patch.object(frappe, "get_cached_value", return_value="System User"),
			patch.object(personal_data.privacy_settings, "resources_enabled", return_value=False),
			patch.object(personal_data.privacy_settings, "subject_exports_enabled", return_value=True) as exports,
		):
			personal_data.add_navbar_item(boot)
			self.assertEqual(navbar.settings_dropdown, [configured, other])
			navbar.settings_dropdown = [other]
			personal_data.add_navbar_item(boot)
			personal_data.add_navbar_item(boot)
			# The installed Frappe fork reloads this value after the hook.
			boot.navbar_settings = frappe.get_cached_doc("Navbar Settings")
			menu = frappe.parse_json(frappe.as_json(boot))["navbar_settings"]["settings_dropdown"]
			self.assertEqual([row["route"] for row in menu], ["/app/user-profile", "/app/my-personal-data"])
			exports.return_value = False
			personal_data.add_navbar_item(boot)
			self.assertEqual(navbar.settings_dropdown, [other])

	def test_desk_user_redirects_from_website_even_if_linked_feature_is_off(self):
		from dinext_common.infosec import privacy_settings
		from dinext_common.www import personal_data_downloads, privacy_consents

		for page, controls, exports in ((privacy_consents, False, True), (personal_data_downloads, True, False)):
			with (
				self.subTest(page=page.__name__),
				local_value("session", frappe._dict(user="desk@example.test")),
				local_value("flags", frappe._dict()),
				patch.object(privacy_settings, "desk_user", return_value=True),
				patch.object(privacy_settings, "resources_enabled", return_value=controls),
				patch.object(privacy_settings, "subject_exports_enabled", return_value=exports),
			):
				with self.assertRaises(frappe.Redirect) as redirect:
					page.get_context(frappe._dict())
				self.assertEqual(redirect.exception.http_status_code, 302)
				self.assertEqual(frappe.flags.redirect_location, privacy_settings.DESK_PAGE)

	def test_managed_native_form_is_refused_with_instruction_before_processing(self):
		from dinext_common.infosec import privacy_export

		with (
			local_value("flags", frappe._dict(in_web_form=True)),
			local_value("session", frappe._dict(user="Guest")),
			patch.object(privacy_export, "enabled", return_value=True),
			patch("frappe.translate.get_all_translations", return_value={}),
			self.assertRaisesRegex(frappe.PermissionError, "managed personal data|Managed personal data"),
		):
			privacy_export.SubjectDataRequest({"doctype": privacy_export.REQUEST, "user": "subject@example.test"}).insert()
