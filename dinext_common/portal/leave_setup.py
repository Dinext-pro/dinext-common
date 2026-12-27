"""Compatibility entry points for existing sites."""

import frappe


def configure(*args, **kwargs):
	return frappe.get_attr("dinext_portal.portal.leave_setup.configure")(*args, **kwargs)


def configure_site(*args, **kwargs):
	return frappe.get_attr("dinext_portal.portal.leave_setup.configure_site")(*args, **kwargs)
