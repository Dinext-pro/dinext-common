"""Select a subset of the native transition role using existing Frappe records."""

from __future__ import annotations

from collections.abc import Iterable

import frappe
from frappe import _

APPROVER_SOURCES = ("Role", "User Field", "User Group", "Child Table", "Registered Source")


def registered_sources(document_type: str) -> list[str]:
	return sorted(set(frappe.get_hooks("workflow_approval_candidate_sources", {}).get(document_type, ())))


def user_fields(document_type: str, *, child_table: bool) -> list[dict[str, str]]:
	fields = frappe.get_meta(document_type).fields
	if not child_table:
		return [
			{"value": field.fieldname, "label": _(field.label or field.fieldname)}
			for field in fields if field.fieldtype == "Link" and field.options == "User"
		]
	choices = []
	for field in fields:
		if field.fieldtype not in {"Table", "Table MultiSelect"} or not field.options:
			continue
		for child in user_fields(field.options, child_table=False):
			choices.append({
				"value": f"{field.fieldname}.{child['value']}",
				"label": f"{_(field.label or field.fieldname)} / {child['label']}",
			})
	return choices


def validate_approver_source(document_type: str, transition) -> None:
	source = transition.get("custom_approver_source") or "Role"
	if source not in APPROVER_SOURCES:
		raise ValueError(_("Select a valid approval candidate source."))
	if source in {"User Field", "Child Table"}:
		fields = user_fields(document_type, child_table=source == "Child Table")
		if transition.get("custom_approver_field") not in {field["value"] for field in fields}:
			raise ValueError(_("Select a field linked to User for this approval source."))
	if source == "User Group" and not transition.get("custom_approver_group"):
		raise ValueError(_("Select a User Group for this approval source."))
	if source == "Registered Source" and transition.get("custom_approver_provider") not in registered_sources(document_type):
		raise ValueError(_("Select an installed approval candidate source for this document type."))


def filter_approval_candidates(doc, transition, role_users: Iterable[str], *, for_update: bool = False) -> set[str]:
	"""A configured source can narrow the native role but cannot grant it."""
	users = set(role_users)
	source = transition.get("custom_approver_source") or "Role"
	if source == "Role" or not users:
		return users
	try:
		validate_approver_source(doc.get("doctype") or "", transition)
	except ValueError:
		return set()
	if source == "User Field":
		selected = [doc.get(transition.get("custom_approver_field"))]
	elif source == "Child Table":
		parent, child = transition.get("custom_approver_field").split(".", 1)
		selected = [row.get(child) for row in doc.get(parent) or ()]
	elif source == "User Group":
		selected = frappe.get_all("User Group Member", filters={
			"parent": transition.get("custom_approver_group"),
			"parenttype": "User Group", "parentfield": "user_group_members",
		}, pluck="user")
	else:
		from dinext_common.workflow_approval.engine import domain_handler

		resolver = domain_handler(doc.get("doctype"), "resolve_approvers")
		provider = transition.get("custom_approver_provider")
		options = {"for_update": True} if for_update else {}
		selected = resolver(doc, transition, provider, **options) if resolver else ()
	return users.intersection(name for name in (selected or ()) if isinstance(name, str))


@frappe.whitelist()
def get_approval_candidate_choices(document_type: str) -> dict:
	if not frappe.has_permission("Workflow", "read"):
		raise frappe.PermissionError
	return {
		"fields": user_fields(document_type, child_table=False) + user_fields(document_type, child_table=True),
		"providers": registered_sources(document_type),
	}
