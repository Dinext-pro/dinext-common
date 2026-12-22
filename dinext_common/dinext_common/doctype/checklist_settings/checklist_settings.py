from frappe.model.document import Document

from dinext_common.checklists.schema import configure


class ChecklistSettings(Document):
	def validate(self):
		configure(self)
