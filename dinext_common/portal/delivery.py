"""Compatibility entry points for existing sites."""

import frappe


def deliver(*args, **kwargs):
	return frappe.get_attr("dinext_portal.portal.delivery.deliver")(*args, **kwargs)


def dispatch_due(*args, **kwargs):
	return frappe.get_attr("dinext_portal.portal.delivery.dispatch_due")(*args, **kwargs)
