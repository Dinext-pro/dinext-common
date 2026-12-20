from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.portal import employee_events as events
from dinext_common.portal.cabinets import data


class TestPortalEmployeeAvatars(FrappeTestCase):
	def test_employee_portrait_requires_employee_and_file_access(self):
		people = [frappe._dict(name=key, image=image) for key, image in (
			("visible", "/files/portrait.png"),
			("denied", "/files/other.png"),
			("private", "/private/files/hidden.png"),
		)]
		with (
			patch.object(data, "read", return_value=people),
			patch.object(frappe, "has_permission", side_effect=lambda _doctype, _ptype, doc: doc == "visible" or doc == "private"),
			patch.object(frappe, "get_all", return_value=["hidden-file"]),
		):
			self.assertEqual(data.employee_photos(("denied", "private", "visible")), {"visible": "/files/portrait.png"})

	def test_portrait_uses_the_same_site_file_policy_as_the_directory(self):
		self.assertEqual(
			events.person_photo(frappe._dict(image="/files/portrait.png")), {"photo": "/files/portrait.png"}
		)
		self.assertEqual(events.person_photo(frappe._dict(image="https://example.invalid/avatar.png")), {})
