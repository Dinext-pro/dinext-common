from frappe.model.document import Document

from dinext_common.portal import announcements


class DeskAnnouncementSettings(Document):
	def validate(self):
		announcements.validate(self)

	def on_update(self):
		announcements.invalidate()
