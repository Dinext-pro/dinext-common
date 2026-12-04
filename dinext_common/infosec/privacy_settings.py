"""Site switches for the reusable privacy controls."""

import frappe
from frappe.utils import cint

from dinext_common.infosec.settings import SETTINGS


def _enabled(field):
	try:
		return bool(cint(frappe.get_cached_doc(SETTINGS).get(field)))
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return False


def resources_enabled():
	return _enabled("enable_privacy_controls")


def subject_exports_enabled():
	return _enabled("enable_subject_exports")
