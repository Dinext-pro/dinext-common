import frappe
from frappe.model.delete_doc import check_if_doc_is_dynamically_linked, check_if_doc_is_linked

from dinext_common.infosec import settings, workspace

CATALOG = "Dinext Workspace Settings"


def execute():
	settings.ensure_roles()
	legacy = settings.LEGACY_ACTION_ROLES
	assigned = set(frappe.get_all("Has Role", filters={
		"role": ["in", list(legacy.values())],
		"parenttype": ["in", ["User", "Role Profile"]],
	}, pluck="role"))

	for doctype in ("Workspace", CATALOG):
		_update_role_rows(doctype, workspace.WORKSPACE, set(legacy.values()), assigned)

	destinations = [
		("Report", name, legacy[action]) for action, name in workspace.REPORTS.items()
	]
	destinations.append(("Page", "audit-snapshots", legacy["snapshot"]))
	for element, target, previous in destinations:
		_update_role_rows(element, target, {previous}, assigned)
		frappe.db.set_value(
			"Dinext Workspace Settings Item",
			{
				"parent": workspace.WORKSPACE,
				"parenttype": CATALOG,
				"parentfield": "items",
				"source_app": "dinext_common",
				"element_type": element,
				"target": target,
				"required_role": previous,
			},
			"required_role",
			None,
			update_modified=False,
		)

	for action in ("application", "administrative"):
		role = legacy[action]
		if role in assigned:
			_keep_legacy_report_permission(role)

	frappe.clear_document_cache(CATALOG, workspace.WORKSPACE)
	frappe.clear_cache(doctype=CATALOG)
	for role in sorted(set(legacy.values()) - assigned):
		_remove_unused_role(role)


def _update_role_rows(doctype, name, previous_roles, assigned):
	parent = {"parenttype": doctype, "parent": name, "parentfield": "roles"}
	rows = frappe.db.get_values("Has Role", parent, ["role", "idx"], as_dict=True, for_update=True)
	existing = {row.role for row in rows}
	if not previous_roles.issubset(existing):
		return
	if settings.AUDITOR_ROLE not in existing:
		frappe.get_doc({
			"doctype": "Has Role", **parent,
			"role": settings.AUDITOR_ROLE, "idx": max(row.idx or 0 for row in rows) + 1,
		}).db_insert()
	unused = previous_roles - assigned
	if unused:
		frappe.db.delete("Has Role", {**parent, "role": ["in", sorted(unused)]})
	frappe.clear_document_cache(doctype, name)


def _keep_legacy_report_permission(role):
	# Custom DocPerm rules still take precedence over the standard permission rows.
	permission = {"parent": CATALOG, "parenttype": "DocType", "parentfield": "permissions", "role": role}
	if not frappe.db.exists("DocPerm", {**permission, "permlevel": 0}):
		frappe.get_doc({"doctype": "DocPerm", **permission, "read": 1, "report": 1}).db_insert()


def _remove_unused_role(role):
	if not frappe.db.exists("Role", role):
		return
	doc = frappe.get_doc("Role", role, for_update=True)
	if doc.is_custom or doc.disabled or not doc.desk_access or doc.home_page or doc.restrict_to_domain or doc.two_factor_auth:
		return
	try:
		check_if_doc_is_linked(doc)
		check_if_doc_is_dynamically_linked(doc)
	except frappe.LinkExistsError:
		frappe.clear_last_message()
		return
	frappe.delete_doc("Role", role, ignore_permissions=True)
