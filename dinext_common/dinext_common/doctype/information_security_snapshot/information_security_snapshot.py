import frappe
from frappe import _
from frappe.model.document import Document


class InformationSecuritySnapshot(Document):
	def validate(self):
		frappe.throw(_("Security snapshots are maintained by the audit service."), frappe.PermissionError)

	on_trash = validate
