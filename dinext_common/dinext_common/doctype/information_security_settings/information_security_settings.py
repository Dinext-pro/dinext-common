from frappe.model.document import Document

from dinext_common.infosec.settings import record_settings_change, validate_settings


class InformationSecuritySettings(Document):
	def validate(self):
		validate_settings(self)

	def on_update(self):
		record_settings_change(self)
