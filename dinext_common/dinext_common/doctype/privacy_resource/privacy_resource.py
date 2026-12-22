from frappe.model.document import Document

from dinext_common.infosec.privacy_access import invalidate_resources, validate_resource
from dinext_common.infosec.privacy_events import record_configuration


class PrivacyResource(Document):
	def validate(self):
		validate_resource(self)

	def on_update(self):
		invalidate_resources()
		record_configuration(self)

	def on_trash(self):
		invalidate_resources()
		record_configuration(self, "on_trash")
