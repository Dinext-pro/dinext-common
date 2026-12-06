"""Site switches for the reusable privacy controls."""

import frappe
from frappe.utils import cint

from dinext_common.infosec.settings import SETTINGS

DESK_PAGE = "/app/my-personal-data"
CONSENT_PAGE = "/privacy-consents"
DOWNLOAD_PAGE = "/personal-data-downloads"
NATIVE_REQUEST_PATHS = frozenset({"/request-data", "/request-data/new"})


def desk_user(user=None):
	user = user or frappe.session.user
	return bool(user and user not in ("Guest", "System") and frappe.get_cached_value("User", user, "user_type") == "System User")


def page_for(website_page, user=None):
	return DESK_PAGE if desk_user(user) else website_page


def redirect_desk_user():
	if desk_user():
		frappe.flags.redirect_location = DESK_PAGE
		raise frappe.Redirect(302)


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
