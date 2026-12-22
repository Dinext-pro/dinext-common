import re

import frappe
from frappe import _
from frappe.model.document import Document

from dinext_common.infosec import privacy_consent as consent
from dinext_common.infosec import privacy_events


class PrivacyConsentPolicy(Document):
	before_rename = consent.immutable

	def validate(self):
		consent.require_manager()
		if not self.is_new() or self.active_version or self.revision:
			consent.immutable()
		if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", self.policy_key or ""):
			raise frappe.ValidationError(_("Enter a lowercase policy key with letters, numbers, hyphens or underscores."))

	def on_update(self):
		privacy_events.record_configuration(self)

	def on_trash(self):
		consent.require_manager()
		if self.active_version:
			consent.immutable()
		privacy_events.record_configuration(self, "on_trash")
