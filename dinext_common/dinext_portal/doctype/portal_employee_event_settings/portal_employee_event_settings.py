import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from dinext_common.infosec import privacy_consent


class PortalEmployeeEventSettings(Document):
	def validate(self):
		if self.get("new_colleague_days") is None:
			self.new_colleague_days = self.meta.get_field("new_colleague_days").default
		for kind in ("birthday", "anniversary", "new_colleague"):
			if not 1 <= cint(self.get(f"{kind}_days")) <= 366:
				frappe.throw(_("Choose a period from 1 to 366 days."))
			if self.get(f"{kind}_enabled") and not self.get(f"{kind}_roles"):
				frappe.throw(_("Select at least one audience role for each enabled event."))
		if self.birthday_policy and self.has_value_changed("birthday_policy"):
			if not frappe.has_permission(privacy_consent.POLICY, "select", doc=self.birthday_policy):
				frappe.throw(
					_("Selecting a new birthday policy requires access to published consent policies."),
					frappe.PermissionError,
				)
		if self.birthday_enabled:
			if not privacy_consent.resources_enabled():
				frappe.throw(_("Enable privacy controls before publishing birthdays."))
			if not self.birthday_policy or not frappe.db.get_value(
				privacy_consent.POLICY, self.birthday_policy, "active_version"
			):
				frappe.throw(_("Select a published birthday consent policy."))
