import frappe
from frappe import _

from dinext_common.infosec import privacy_consent as consent
from dinext_common.infosec import privacy_settings

no_cache = 1
sitemap = 0


def get_context(context):
	frappe.local.privacy_consent_response = True
	privacy_settings.redirect_desk_user()
	user = frappe.session.user
	if not user or user in {"Guest", "System"} or not privacy_settings.resources_enabled():
		raise frappe.PermissionError
	context.title = _("Privacy consents")
	context.show_sidebar = True
	context.consents = consent.personal_terms(user, include_terms=True)
	context.can_decide = not consent.impersonated()
	context.show_downloads = privacy_settings.subject_exports_enabled()
