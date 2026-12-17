"""Server side adapters for configurable widgets. Resolve data as the current viewer."""

import json

import frappe
from frappe.desk.desktop import Workspace
from frappe.desk.doctype.route_history.route_history import frequently_visited_links

from ..permissions import require, with_roles
from .lists import build_section_personal_lists
from .navigation import _recent_candidates
from .records import RECORD_TYPES

LISTS = ("assigned", "liked", "attention")
OPERATORS = {"=", "!=", ">", "<", ">=", "<=", "in", "not in", "like", "not like", "is", "between", "timespan"}


def filters(raw, doctype):
	# Accept FilterGroup rows. Never evaluate expressions supplied by a dashboard author.
	if not raw:
		return []
	values = json.loads(raw)
	require(doctype and isinstance(values, list) and len(values) <= 40)
	meta = frappe.get_meta(doctype)
	valid = set(meta.get_permitted_fieldnames()) | {"name", "modified", "creation", "owner", "docstatus"}
	rows = []
	for row in values:
		require(isinstance(row, list) and 3 <= len(row) <= 5)
		if len(row) > 3:
			require(row[0] == doctype)
			row = row[1:4]
		field, op, value = row
		require(isinstance(field, str) and field in valid and isinstance(op, str) and op.lower() in OPERATORS)
		require(
			all(type(v) in (str, int, float, bool) for v in (value if isinstance(value, list) else [value]))
		)
		rows.append([field, op, value])
	return rows


def link(access, kind, target, label):
	route = access.card_route(kind, target)
	if not route:
		return None
	item = {"label": label or target, "link_to": target, "link_type": kind}
	if kind == "Report":
		doc = frappe.get_cached_doc("Report", target)
		item.update(
			is_query_report=int(doc.report_type != "Report Builder"),
			report_ref_doctype=doc.ref_doctype,
			ref_doctype=doc.ref_doctype,
		)
	if kind in ("Workspace", "URL"):
		item.update(url=route, route=route, link_type="URL")
	return item


def links(access, raw):
	items = []
	for line in raw.splitlines():
		if not line.strip():
			continue
		parts = [part.strip() for part in line.split("|")]
		require(len(parts) in (2, 3) and not any(c in line for c in '<>"'))
		item = link(access, *parts[:2], parts[2] if len(parts) == 3 else "")
		if item:
			items.append(item)
	return {"links": items} if items else None


def resolve_data(context, row):
	"""Return None for unavailable targets. Only installed providers can supply callbacks."""
	kind = row["kind"]
	target = row.get("target")
	target_type = row.get("target_type", "DocType")
	limit = row.get("limit", 5)
	access = context.access
	if kind in ("section", "paragraph", "header", "spacer"):
		return {"text": row.get("text", "")}
	if kind in ("recent", "frequent"):
		routes = (
			_recent_candidates(context.recent)
			if kind == "recent"
			else [item.route for item in frequently_visited_links()]
		)
		return {"items": access.history_routes(routes, limit=limit)}
	if kind == "navigation":
		route = access.card_route(target_type, target)
		return {"route": route} if route else None
	if kind == "card":
		return links(access, row.get("links", ""))
	if kind == "shortcut":
		item = link(access, target_type, target, row.get("title"))
		if not item:
			return None
		view = row.get("view") or "List"
		require(view in ("List", "Tree", "Calendar", "Report Builder", "New", "Dashboard", "Kanban"))
		if target_type == "DocType":
			if view == "New" and not frappe.has_permission(target, "create"):
				return None
			item["stats_filter"] = json.dumps([[target, *f] for f in filters(row.get("filters"), target)])
		return {**item, "type": item["link_type"], "doc_view": view}
	if kind in LISTS and (row.get("list_sources") or (row.get("_inputs") and not target)):
		configs = []
		for source in row.get("list_sources") or row["_inputs"]:
			dt = source["doctype"]
			if not source.get("enabled", True) or not access.card_route("DocType", dt):
				continue
			clauses = filters(json.dumps(source.get("filters", [])), dt)
			configs.append({"document_type": dt, "show_" + kind: True, kind + "_filters": [clauses]})
		group = build_section_personal_lists("", configs, limit=limit, metadata=context.metadata_only)
		if group:
			return {"items": group[kind]}
		return {"items": []} if context.shared else None
	if kind in (*LISTS, "create", "quick_list"):
		if not access.card_route("DocType", target):
			return None
		clauses = filters(row.get("filters"), target)
		if kind == "quick_list":
			return {"document_type": target, "quick_list_filter": json.dumps([[target, *f] for f in clauses])}
		if kind == "create":
			return {"doctype": target} if frappe.has_permission(target, "create") else None
		config = {"document_type": target, "show_" + kind: True, kind + "_filters": [clauses]}
		group = build_section_personal_lists("", [config], limit=limit)
		return {"items": group[kind]} if group else None
	if kind in RECORD_TYPES:
		doctype = RECORD_TYPES[kind]
		if (
			not target
			or target not in context.records.get(kind)
			or not frappe.has_permission(doctype, doc=target)
		):
			return None
		if kind == "custom_block" and not Workspace(context.page, minimal=True).is_custom_block_permitted(
			target
		):
			return None
		if kind == "onboarding":
			workspace = Workspace(context.page)
			workspace.onboarding_list = [target]
			return next(iter(workspace.get_onboardings() or []), None)
		return {kind + "_name": target}
	spec = context.registry.types.get(kind)
	if spec and with_roles(spec.get("roles")):
		options = json.loads(row.get("options") or "{}")
		require(isinstance(options, dict))
		if spec.get("load"):
			return frappe.get_attr(spec["load"])(workspace=context.page.name, options=options)
		return {}
