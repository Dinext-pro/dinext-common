import frappe
from frappe import _
from frappe.model.document import Document

from dinext_common.infosec import privacy_consent as consent
from dinext_common.infosec import privacy_events


class PrivacyConsentVersion(Document):
	before_update_after_submit = consent.immutable
	before_cancel = consent.immutable
	before_rename = consent.immutable

	def validate(self):
		consent.require_manager()
		before = self.get_doc_before_save()
		if before and before.docstatus != 0:
			consent.immutable()
		# Direct creation in a submitted state bypasses the native submit lifecycle.
		if self.is_new() and self.docstatus != 0:
			raise frappe.ValidationError(_("Save the draft before publishing consent terms."))
		self.revision = 0
		for table, field in (("audience", "role"), ("resources", "resource")):
			rows = self.get(table)
			values = [row.get(field) for row in rows]
			if not values or len(set(values)) != len(values) or not all(values):
				raise frappe.ValidationError(_("Select distinct audience roles and protected resources."))
			existing = [row.name for row in rows if row.name]
			if existing and frappe.db.exists(rows[0].doctype, {"name": ["in", existing], "parent": ["!=", self.name]}):
				consent.immutable()

	def before_submit(self):
		head = frappe.db.get_value(consent.POLICY, self.policy, "revision", for_update=True)
		if head is None:
			raise frappe.DoesNotExistError
		self.revision = head + 1

	def on_update(self):
		if self.docstatus == 0:
			privacy_events.record_configuration(self)

	def on_submit(self):
		frappe.db.set_value(consent.POLICY, self.policy, {
			"active_version": self.name, "revision": self.revision,
		})
		privacy_events.record_configuration(self, "on_submit")

	def on_trash(self):
		consent.require_manager()
		if self.docstatus != 0:
			consent.immutable()
		privacy_events.record_configuration(self, "on_trash")
