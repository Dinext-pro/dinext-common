"""Compatibility for callers using the initial chart import path."""

import frappe


def __getattr__(name):
	if name in ("get_chart", "get_employee_context", "get_filter_options") and "dinext_portal" in frappe.get_installed_apps():
		return frappe.get_attr(f"dinext_portal.portal.organization_chart.{name}")
	raise AttributeError(name)
