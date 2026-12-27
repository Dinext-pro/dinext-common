"""Compatibility imports for extensions written before Dinext Portal was separated."""

import frappe


class _CabinetService:
	def __init__(self, section):
		self._section = section

	def __getattr__(self, name):
		# Extension modules can be imported once and used by multiple sites.
		if name.startswith("_") or "dinext_portal" not in frappe.get_installed_apps(_ensure_on_bench=True):
			raise AttributeError(name)
		services = frappe.get_module("dinext_portal.integrations")
		return getattr(getattr(services, self._section), name)


data = _CabinetService("data")
registry = _CabinetService("registry")
widgets = _CabinetService("widgets")
