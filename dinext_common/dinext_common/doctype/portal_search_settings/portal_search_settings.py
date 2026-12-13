from frappe.model.document import Document

from dinext_common.portal import search_settings


class PortalSearchSettings(Document):
	def validate(self):
		search_settings.validate(self)

	def on_update(self):
		if self.enabled:
			search_settings.share_report_metadata()
			search_settings.queue_rebuild()
