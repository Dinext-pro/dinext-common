"""Compatibility entry points for existing sites."""

import frappe


def reconcile_pending(*args, **kwargs):
	return frappe.get_attr("dinext_portal.portal.leave.reconcile_pending")(*args, **kwargs)
