from frappe.model.document import Document

from dinext_common.infosec.privacy_consent import immutable


class PrivacyConsentResource(Document):
	# Parent Document saves its rows together with the version it validates.
	before_insert = immutable
	validate = immutable
	on_trash = immutable
	before_rename = immutable
