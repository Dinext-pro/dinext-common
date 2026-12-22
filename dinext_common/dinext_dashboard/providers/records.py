"""Discover configured Desk widgets independently of their Workspace placements."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.db_query import DatabaseQuery

from dinext_common.permission_checks import quiet_permission_checks

RECORD_TYPES = {
	"number_card": "Number Card",
	"chart": "Dashboard Chart",
	"custom_block": "Custom HTML Block",
	"onboarding": "Module Onboarding",
}


class _NumberCardQuery(DatabaseQuery):
	"""Keep the normal list permissions when a Frappe v15 allowlist is empty."""

	def get_permission_query_conditions(self):
		condition = super().get_permission_query_conditions() or ""
		# The native hook emits IN () for a user without any reports. An empty
		# branch must never match, while the other card types still participate.
		for field in ("report_name", "document_type", "module"):
			condition = condition.replace(f"`{field}` IN ()", f"`{field}` IN (NULL)")
		return condition


def _choices(doctype, method):
	search = frappe.get_attr(frappe.override_whitelisted_method(method))
	return {
		row[0]
		for row in search(doctype=doctype, txt="", searchfield="name", start=0, page_len=0, filters={}) or []
	}


def _records(kind):
	doctype = RECORD_TYPES[kind]
	if not frappe.has_permission(doctype, "read"):
		return
	options = {"fields": ["name", "module"], "limit_page_length": 0, "order_by": "name"}
	roles = defaultdict(set)
	if kind == "number_card":
		# Use the installed lookup (including monitoring cards), plus list permissions.
		names = _choices(doctype, "frappe.desk.doctype.number_card.number_card.get_cards_for_user")
		options["filters"] = {"name": ["in", list(names)]}
		options["fields"].append("label")
	elif kind == "chart":
		options["or_filters"] = {"owner": frappe.session.user, "is_public": 1}
	elif kind == "custom_block":
		names = _choices(
			doctype, "frappe.desk.doctype.custom_html_block.custom_html_block.get_custom_blocks_for_user"
		)
		options["filters"] = {"name": ["in", list(names)]}
		options["fields"] = ["name"]
	else:
		if not frappe.get_system_settings("enable_onboarding"):
			return
		# Match ModuleOnboarding.check_completion without loading each step or
		# marking a module complete as a side effect of browsing the catalog.
		steps = frappe.get_all("Onboarding Step", filters={"is_complete": 0, "is_skipped": 0}, pluck="name")
		pending = frappe.get_all(
			"Onboarding Step Map",
			filters={"parenttype": doctype, "step": ["in", steps]},
			pluck="parent",
		)
		options["filters"] = {"is_complete": 0, "name": ["in", pending]}
		options["fields"].append("title")
	if kind in ("onboarding", "custom_block", "chart"):
		table = "Onboarding Permission" if kind == "onboarding" else "Has Role"
		for row in frappe.get_all(table, filters={"parenttype": doctype}, fields=["parent", "role"]):
			roles[row.parent].add(row.role)
	user_roles = set(frappe.get_roles())
	if kind == "number_card":
		rows = _NumberCardQuery(doctype).execute(**options)
	else:
		rows = frappe.get_list(doctype, **options)
	for row in rows:
		allowed = roles[row.name]
		if kind == "onboarding":
			allowed.add("System Manager")
		if allowed and not allowed.intersection(user_roles):
			continue
		yield row


class Records:
	"""The index lives only for the current dashboard request."""

	def __init__(self):
		self.rows = {}

	def get(self, kind):
		if kind not in self.rows:
			with quiet_permission_checks():
				try:
					self.rows[kind] = {row.name: row for row in _records(kind)}
				except frappe.PermissionError:
					self.rows[kind] = {}
		return self.rows[kind]

	def entries(self):
		for kind, doctype in RECORD_TYPES.items():
			for row in self.get(kind).values():
				module = row.module or frappe.get_meta(doctype).module
				yield {
					"kind": kind,
					"title": _(row.label or row.title or row.name),
					"module": module,
					"category": _(doctype),
					"app": frappe.local.module_app.get(frappe.scrub(module)),
					"definition": {"kind": kind, "target": row.name},
				}
