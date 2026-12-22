"""Project the native Workspace snapshot onto its configuration fields, never runtime objects."""

import json
from html import unescape

import frappe

from .dependencies import check, check_fields, text
from .providers.records import RECORD_TYPES
from .providers.snapshot import TABLES
from .providers.workspace import CUSTOM_CARDS, identified_blocks
from .registry import NATIVE

BLOCK_TABLES = {
	"number_cards": "number_card",
	"charts": "chart",
	"custom_blocks": "custom_block",
	"shortcuts": "shortcut",
	"quick_lists": "quick_list",
	"links": "card",
}


def table_fields(field):
	table = frappe.get_meta("Workspace").get_field(field).options
	return {
		df.fieldname
		for df in frappe.get_meta(table).fields
		if not df.get("is_custom_field") and df.fieldtype not in frappe.model.no_value_fields
	}


def native_snapshot(snapshot, deps):
	check(isinstance(snapshot, dict) and set(snapshot) == {"blocks", "tables"})
	blocks, tables = snapshot["blocks"], snapshot["tables"]
	check(isinstance(blocks, list) and len(blocks) <= 1000)
	check(isinstance(tables, dict) and tables.keys() <= set(TABLES))
	result = {"blocks": [], "tables": {field: [] for field in TABLES}}
	refs = {}
	for block in blocks:
		check(isinstance(block, dict) and block.keys() <= {"id", "type", "data", "widget"})
		check(text(block.get("type")) and (block.get("id") is None or isinstance(block["id"], str)))
		kind = block["type"]
		if "widget" in block:
			deps.widget(block["widget"])
			check(block["widget"].get("kind"))
			result["blocks"].append({k: block[k] for k in ("id", "type", "widget") if k in block})
			continue
		check(kind in NATIVE)
		key = kind + "_name"
		fields = {key, "col", "text", "level"}
		data = block.get("data", {})
		if deps.exporting:
			data = {k: v for k, v in data.items() if k in fields}
		check_fields(data, fields)
		if data.get("text"):
			check(isinstance(data["text"], str))
			data["text"] = frappe.utils.sanitize_html(data["text"])
		if kind in BLOCK_TABLES.values() or kind == "onboarding":
			check(text(data[key]))
			refs.setdefault(kind, set()).add(unescape(data[key]))
		if kind == "onboarding":
			deps.record(RECORD_TYPES[kind], data[key])
		result["blocks"].append({**block, "data": data})
	if "card" in refs:
		refs["card"].update(CUSTOM_CARDS)
	for field, rows in tables.items():
		check(isinstance(rows, list) and len(rows) <= 2000)
		fields = table_fields(field)
		kind = BLOCK_TABLES[field]
		required = refs.get(kind, set())
		label = None
		used = set()
		for row in rows:
			check(isinstance(row, dict))
			if deps.exporting:
				row = {k: v for k, v in row.items() if k in fields and v is not None}
			check_fields(row, fields)
			# Workspace can contain old, unused child records. Export only rows that back
			# actual blocks, keeping every link belonging to a referenced card together.
			if field != "links" or row.get("type") == "Card Break":
				fallback = {"shortcut": "link_to", "quick_list": "document_type"}.get(kind, kind + "_name")
				label = unescape(row.get("label") or row.get(fallback) or "")
			if label not in required:
				continue
			used.add(label)
			if kind in RECORD_TYPES:
				deps.record(RECORD_TYPES[kind], row[kind + "_name"])
			if field in ("shortcuts", "links") and row.get("type") != "Card Break":
				if row.get("type") in ("URL", "url"):
					deps.link("URL", row.get("url") or row.get("link_to"))
				else:
					dt = row.get("link_type") or row.get("type")
					deps.link(
						{"doctype": "DocType", "report": "Report", "page": "Page"}.get(dt, dt), row["link_to"]
					)
				for name in (row.get("dependencies") or "").split(","):
					if name.strip():
						deps.link("DocType", name.strip())
			if field == "quick_lists":
				deps.link("DocType", row["document_type"])
			for key, dt in (
				("report_ref_doctype", "DocType"),
				("kanban_board", "Kanban Board"),
				("restrict_to_domain", "Domain"),
				("only_for", "Country"),
			):
				if row.get(key):
					deps.link(dt, row[key])
			for key in ("stats_filter", "quick_list_filter"):
				if row.get(key):
					check(isinstance(json.loads(row[key]), list | dict))
			result["tables"][field].append(row)
		refs[kind] = required - used
	for kind in BLOCK_TABLES.values():
		for name in sorted(refs.get(kind, set())):
			if kind != "card" or name not in CUSTOM_CARDS:
				deps.status(NATIVE[kind], name, "missing")
	return result


def native_ids(snapshot):
	return {
		key: block.get("widget", {}).get("kind", block["type"])
		for key, block in identified_blocks(snapshot["blocks"])
	}
