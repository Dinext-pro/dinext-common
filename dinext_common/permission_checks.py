"""Keep background permission checks out of the Desk message log."""

from contextlib import contextmanager

import frappe


@contextmanager
def quiet_permission_checks():
	"""A denied candidate is an omitted row, so keep its diagnostics out of Desk."""
	previous_mute = frappe.flags.mute_messages
	previous_error = frappe.flags.error_message
	frappe.flags.mute_messages = True
	try:
		yield
	finally:
		frappe.flags.mute_messages = previous_mute
		frappe.flags.error_message = previous_error
