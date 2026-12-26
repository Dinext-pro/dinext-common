"""Compatibility entry points for existing sites."""

import frappe


def portal_search(*args, **kwargs):
	return frappe.get_attr("dinext_portal.portal.staff_records.portal_search")(*args, **kwargs)
