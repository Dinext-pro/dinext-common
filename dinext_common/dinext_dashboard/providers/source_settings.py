"""Read-only settings for an already resolved dashboard widget."""

import json
from html import unescape

import frappe
from frappe.utils import strip_html

from .records import RECORD_TYPES
from .widgets import LISTS, filters

TARGET_TYPES = {"doctype": "DocType", "page": "Page", "report": "Report", "url": "URL"}


def _target_type(kind):
	return TARGET_TYPES.get(kind, kind)


def _filter_settings(doctype, raw):
	if not raw:
		return []
	try:
		values = frappe.parse_json(raw)
		if isinstance(values, dict):
			# Older Workspace shortcuts and lists store {field: [operator, value]}.
			if any(not isinstance(rule, list) or len(rule) != 2 for rule in values.values()):
				return None
			values = [[field, *rule] for field, rule in values.items()]
		clauses = filters(json.dumps(values), doctype)
		meta = frappe.get_meta(doctype)
		return [[meta.get_translated_label(field), op, value] for field, op, value in clauses]
	except (ValueError, TypeError, frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError):
		# A legacy filter can be unreadable even while the native block can render.
		return None


def _record_settings(kind, name):
	doctype = RECORD_TYPES[kind]
	settings = {"target_type": doctype}
	if name:
		try:
			record = frappe.get_cached_doc(doctype, name)
			if frappe.has_permission(doctype, "read", doc=record):
				settings["record"] = {"doctype": doctype, "name": record.name}
		except (frappe.DoesNotExistError, frappe.PermissionError):
			pass
	return settings


def describe_source(row, data):
	"""Describe the effective source using the same data the viewer can render."""
	kind = row["kind"]
	if kind in RECORD_TYPES:
		return _record_settings(
			kind, row.get("target") or data.get(f"{kind}_name") or row.get("_record_name")
		)
	if kind == "navigation":
		if row.get("target"):
			return {"target_type": row.get("target_type") or "DocType", "target": row["target"]}
		return row.get("_source_target") or {"target": data.get("route")}
	if kind == "shortcut":
		target_type = row.get("target_type") or _target_type(data.get("type"))
		target = row.get("target") or data.get("link_to") or data.get("url")
		if target_type == "URL" and not row.get("target"):
			target = data.get("url") or target
		settings = {"target_type": target_type, "target": target}
		if target_type == "DocType":
			settings.update(
				view=data.get("doc_view") or "List",
				filters=_filter_settings(target, data.get("stats_filter")),
			)
		return settings
	if kind == "card":
		return {
			"links": [
				{
					"label": link.get("label"),
					"target_type": _target_type(link.get("link_type")),
					"target": link.get("url") or link.get("link_to"),
				}
				for link in data.get("links", ())
			]
		}
	if kind in ("header", "paragraph"):
		return {"text": row.get("text") or unescape(strip_html(data.get("text") or ""))}
	if kind == "create":
		return {"target_type": "DocType", "target": data.get("doctype")}
	if kind == "quick_list":
		doctype = data.get("document_type")
		return {
			"target_type": "DocType",
			"target": doctype,
			"filters": _filter_settings(doctype, data.get("quick_list_filter")),
		}
	if kind in LISTS:
		inputs = row.get("list_sources") or (row.get("_inputs") if not row.get("target") else None)
		if inputs:
			return {
				"list_sources": [
					{
						"doctype": item["doctype"],
						"enabled": item.get("enabled", True),
						"filters": _filter_settings(item["doctype"], item.get("filters")),
					}
					for item in inputs
				]
			}
		if doctype := row.get("target"):
			return {
				"target_type": "DocType",
				"target": doctype,
				"filters": _filter_settings(doctype, row.get("filters")),
			}
	return {}
