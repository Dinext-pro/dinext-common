from frappe.model.document import Document

from dinext_common.infosec.role_conflicts import lock_membership, validate_policy
from dinext_common.infosec.settings import record_settings_change, validate_settings


class InformationSecuritySettings(Document):
	def insert(self, *args, **kwargs):
		lock_membership(policy=True)
		return super().insert(*args, **kwargs)

	def _save(self, *args, **kwargs):
		lock_membership(policy=True)
		return super()._save(*args, **kwargs)

	def validate(self):
		from dinext_common.infosec.privacy_access import validate_activation

		validate_settings(self)
		validate_policy(self)
		validate_activation(self)

	def on_update(self):
		if self.has_value_changed("enable_privacy_controls"):
			from dinext_common.infosec.privacy_access import invalidate_resources

			invalidate_resources()
		record_settings_change(self)
