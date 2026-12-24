import frappe
from frappe import _
from frappe.model.document import Document


class ChecklistEvent(Document):
	def validate(self):
		self._deny_changes()

	def on_trash(self):
		self._deny_changes()

	def before_rename(self, *args, **kwargs):
		self._deny_changes()

	@staticmethod
	def _deny_changes():
		frappe.throw(_("Checklist history can only be recorded by the server."), frappe.PermissionError)
