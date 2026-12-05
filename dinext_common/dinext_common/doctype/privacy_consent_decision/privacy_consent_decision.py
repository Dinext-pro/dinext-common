import frappe
from frappe.model.document import Document

from dinext_common.infosec.privacy_consent import DECISION, immutable


class PrivacyConsentDecision(Document):
	before_insert = immutable
	validate = immutable
	on_trash = immutable
	before_rename = immutable


def on_doctype_update():
	frappe.db.add_unique(DECISION, ["subject_id", "version", "revision"], constraint_name="privacy_subject_decision")
