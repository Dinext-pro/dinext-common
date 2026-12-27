from frappe.email.doctype.notification.notification import Notification

from dinext_common.email_localization import email_language


class DinextNotification(Notification):
	"""Use the mail language for rules that supply the address in their render context."""

	def send_an_email(self, doc, context):
		if "dinext_email_recipient" in context:
			with email_language(context["dinext_email_recipient"]):
				return super().send_an_email(doc, context)
		return super().send_an_email(doc, context)
