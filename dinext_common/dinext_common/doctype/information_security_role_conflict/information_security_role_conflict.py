import frappe
from frappe import _
from frappe.model.document import Document


class InformationSecurityRoleConflict(Document):
	def validate(self):
		frappe.throw(_("Change incompatible roles through Information Security Settings."), frappe.PermissionError)

	def on_trash(self):
		self.validate()
