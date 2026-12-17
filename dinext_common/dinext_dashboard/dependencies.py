"""Portable configuration only. Never treat uploaded JSON as a Frappe document or callback."""

import json
import re

import frappe
from frappe import _
from frappe.desk.doctype.workspace.workspace import is_workspace_manager

from . import layouts
from .permissions import require, with_roles
from .providers.records import RECORD_TYPES
from .providers.widgets import filters
from .registry import BUILTINS

CARD = RECORD_TYPES["number_card"]
CHART = RECORD_TYPES["chart"]
HTML = RECORD_TYPES["custom_block"]
PORTABLE_FIELDS = {
	CARD: set(
		"label type document_type parent_document_type function aggregate_function_based_on filters_json "
		"report_name report_field report_function currency color background_color is_public "
		"show_percentage_stats stats_time_interval show_full_number module".split()
	),
	CHART: set(
		"chart_name chart_type type document_type parent_document_type based_on value_based_on timespan "
		"time_interval timeseries filters_json color group_by_based_on group_by_type aggregate_function_based_on "
		"number_of_groups from_date to_date x_field report_name custom_options is_public heatmap_year "
		"use_report_chart module currency show_values_over_chart".split()
	),
	HTML: {"html", "private"},
}
CHILDREN = {CHART: {"roles": {"role"}, "y_axis": {"y_field", "color"}}, HTML: {"roles": {"role"}}}
TARGETS = {"Workspace", "DocType", "Report", "Page", "URL"}
LINKS = {"Role", "Module Def", "Domain", "Currency", "Country", "Kanban Board", "Dashboard"}
MAX_BYTES = 2 * 1024 * 1024
INERT_HTML = re.compile(r"<(?!/?(?:p|br|b|strong|em|i|u|h[1-6]|ul|ol|li|div|span)\s*/?>)", re.I)


def check(condition):
	if not condition:
		frappe.throw(_("Invalid or unsupported dashboard file."))


def text(value):
	return isinstance(value, str) and 0 < len(value) <= 140 and not any(c in value for c in "<>\x00")


def check_fields(values, fields):
	check(isinstance(values, dict) and values.keys() <= fields)
	for value in values.values():
		check(
			value is None
			or type(value) in (int, float, bool)
			or (isinstance(value, str) and len(value) <= 65536)
		)


def portable(doc):
	"""Export only declarative public records. Installed code and user-owned records stay local."""
	dt = doc.doctype
	if dt not in PORTABLE_FIELDS:
		return
	if dt == HTML:
		if (
			doc.private
			or doc.script
			or doc.style
			or INERT_HTML.search(doc.html or "")
			or frappe.utils.sanitize_html(doc.html or "") != doc.html
		):
			return
	elif (
		not doc.is_public
		or doc.get("source")
		or doc.get("method")
		or doc.get("type") == "Custom"
		or doc.get("chart_type") == "Custom"
		or doc.get("dynamic_filters_json") not in (None, "", "[]", "{}")
		or doc.get("filters_config") not in (None, "", "[]", "{}")
	):
		return
	# JSON normalizes Date and Decimal values before comparing files with local documents.
	result = {key: doc.get(key) for key in PORTABLE_FIELDS[dt] if doc.get(key) is not None}
	for table, fields in CHILDREN.get(dt, {}).items():
		result[table] = [{k: child.get(k) for k in fields} for child in doc.get(table)]
	return json.loads(frappe.as_json(result))


def validate_record(dt, name, definition):
	check(dt in PORTABLE_FIELDS and isinstance(definition, dict))
	children = CHILDREN.get(dt, {})
	check_fields({k: v for k, v in definition.items() if k not in children}, PORTABLE_FIELDS[dt])
	for field, keys in children.items():
		rows = definition.get(field, [])
		check(isinstance(rows, list) and len(rows) <= 200)
		for row in rows:
			check_fields(row, keys)
			check(text(row.get("role" if field == "roles" else "y_field")))
	if dt == HTML:
		html = definition.get("html")
		check(
			not definition.get("private")
			and isinstance(html, str)
			and html == frappe.utils.sanitize_html(html)
		)
		# Only inert formatting is portable, including on sites with relaxed HTML sanitization.
		check(not INERT_HTML.search(html))
		return
	check(definition.get("is_public") == 1 and text(name))
	if dt == CARD:
		check(text(definition.get("label")) and definition.get("type") in ("Document Type", "Report"))
	else:
		check(definition.get("chart_name") == name)
		check(definition.get("chart_type") in ("Count", "Sum", "Average", "Group By", "Report"))
	for field in ("filters_json", "custom_options"):
		if raw := definition.get(field):
			check(isinstance(raw, str) and isinstance(json.loads(raw), list | dict))
	if definition.get("chart_type") == "Report" or definition.get("type") == "Report":
		check(text(definition.get("report_name")))
	else:
		check(text(definition.get("document_type")))
	for field in ("based_on", "value_based_on", "aggregate_function_based_on", "group_by_based_on"):
		if value := definition.get(field):
			check(isinstance(value, str) and re.fullmatch(r"[\w-]+", value))


class Dependencies:
	"""Build the graph from actual references. The file cannot request unrelated inserts."""

	def __init__(self, context, public, incoming=None):
		self.context = context
		self.public = public
		self.exporting = incoming is None
		self.files = {}
		self.rows = {}
		self.create = []
		self.presets = {}
		for entry in incoming or []:
			check(isinstance(entry, dict) and entry.keys() <= {"doctype", "name", "definition"})
			dt, name = entry.get("doctype"), entry.get("name")
			check(dt in (*RECORD_TYPES.values(), layouts.PRESET) and text(name))
			check((dt, name) not in self.files)
			self.files[dt, name] = entry

	def workspace(self, page):
		self.role_list(page["roles"])
		for field, dt in (
			("module", "Module Def"),
			("parent_page", "Workspace"),
			("restrict_to_domain", "Domain"),
		):
			if page.get(field):
				self.link(dt, page[field])

	def status(self, dt, name, state, modified=None):
		check(len(self.rows) < 1500)
		self.rows[dt, name] = {"doctype": dt, "name": name, "state": state, "modified": str(modified or "")}

	def link(self, dt, name):
		check(dt in TARGETS | LINKS)
		check(text(name) or (dt == "URL" and isinstance(name, str) and len(name) <= 1024))
		if (dt, name) in self.rows:
			return
		if dt in TARGETS:
			ok = self.context.access.card_route(dt, name)
		else:
			ok = frappe.db.exists(dt, name)
		self.status(dt, name, "reuse" if ok else "missing")

	def role_list(self, roles):
		check(isinstance(roles, list) and len(roles) <= 200 and all(text(role) for role in roles))
		for role in roles:
			self.link("Role", role)

	def widget(self, row):
		layouts.validate(row)
		self.role_list(row.get("roles", []))
		for source in row.get("list_sources", []):
			dt = source["doctype"]
			self.link("DocType", dt)
			if self.rows["DocType", dt]["state"] == "reuse":
				filters(json.dumps(source.get("filters", [])), dt)
		kind = row.get("kind")
		if kind and kind not in BUILTINS:
			found = kind in self.context.types()
			self.status("Widget Type", kind, "reuse" if found else "missing")
		if row.get("options"):
			check(isinstance(json.loads(row["options"]), dict))
		if preset := row.get("preset"):
			self.record(layouts.PRESET, preset)
			kind = kind or self.presets.get(preset, {}).get("kind")
		if target := row.get("target"):
			if kind in RECORD_TYPES:
				self.record(RECORD_TYPES[kind], target)
			elif kind in BUILTINS:
				dt = (
					(row.get("target_type") or "DocType") if kind in ("shortcut", "navigation") else "DocType"
				)
				self.link(dt, target)
				if dt == "DocType" and row.get("filters") and self.rows[dt, target]["state"] == "reuse":
					filters(row["filters"], target)
		for line in (row.get("links") or "").splitlines():
			if line.strip():
				parts = [item.strip() for item in line.split("|")]
				check(len(parts) in (2, 3) and not any(c in line for c in '<>"'))
				self.link(*parts[:2])

	def _preset(self, value):
		check(isinstance(value, dict) and set(value) == {"title", "roles", "definition", "public"})
		check(text(value["title"]) and type(value["public"]) is bool)
		self.role_list(value["roles"])
		require((value["public"] or not self.public) and with_roles(value["roles"]))
		config = value["definition"]
		layouts.validate(config)
		check(not (set(config) & (layouts.PLACING | layouts.SHARED_FIELDS | {"preset"})))
		check(config.get("kind") or (config.get("source") and config.get("ref")))
		# A public variant can also be used on a private dashboard. In that case
		# the page-level source check alone would permit publishing a private link.
		if value["public"] and not self.public and config.get("source"):
			source = self.context.pages.get(config["source"])
			require(source and source.public)

	def record(self, dt, name):
		check(text(name))
		key = dt, name
		if key in self.rows:
			return
		existing = None
		modified = None
		available = False
		preset = dt == layouts.PRESET
		if preset:
			item = self.context.presets.get(name)
			available = item and (item.get("public") or not self.public)
			if available and item.get("revision"):
				existing = {k: item[k] for k in ("definition", "public", "roles", "title")}
				modified = item["revision"]
		elif dt == RECORD_TYPES["onboarding"]:
			# Completed or temporarily disabled onboarding is hidden from the active
			# catalog. The reference remains part of the saved Workspace configuration.
			if frappe.db.exists(dt, name) and frappe.has_permission(dt, doc=name):
				doc = frappe.get_doc(dt, name)
				available = with_roles(doc.get_allowed_roles())
				modified = doc.modified
		else:
			kind = next(k for k, v in RECORD_TYPES.items() if v == dt)
			available = name in self.context.records.get(kind) and frappe.has_permission(dt, doc=name)
			if available:
				doc = frappe.get_doc(dt, name)
				existing = portable(doc)
				modified = doc.modified
		if self.exporting:
			require(available)
			self.files[key] = {"doctype": dt, "name": name}
			if existing:
				self.files[key]["definition"] = existing
		value = self.files.get(key, {}).get("definition")
		if value is not None:
			if preset:
				self._preset(value)
			else:
				validate_record(dt, name, value)
		if available:
			state = "different" if value and value != existing else "reuse"
		elif not value or frappe.db.exists(dt, name) or (preset and name in self.context.registry.presets):
			state = "missing"
		elif not preset and not frappe.has_permission(dt, "create"):
			state = "missing"
		else:
			if preset:
				require(not value["public"] or is_workspace_manager())
				check(layouts.KEY.fullmatch(name) and name not in layouts.RESERVED)
			state = "create"
			self.create.append((dt, name, value))
		self.status(dt, name, state, modified)
		config = existing if available else value
		if not config:
			return
		if preset:
			self.presets[name] = config["definition"]
			self.widget(config["definition"])
		else:
			for field, link in (
				("document_type", "DocType"),
				("parent_document_type", "DocType"),
				("report_name", "Report"),
				("currency", "Currency"),
				("module", "Module Def"),
			):
				if config.get(field):
					self.link(link, config[field])
			self.role_list([r["role"] for r in config.get("roles", [])])

	def insert(self):
		for dt, name, values in self.create:
			if dt == layouts.PRESET:
				doc = frappe.new_doc(dt)
				doc.scope_user = layouts.PUBLIC if values["public"] else frappe.session.user
				doc.title = values["title"]
				doc.definition = json.dumps(values["definition"], ensure_ascii=False)
				doc.set("roles", [{"role": role} for role in values["roles"]])
				# Like save_preset, only after checking scope, roles and Workspace management.
				doc.insert(set_name=name, ignore_permissions=True)
			else:
				frappe.get_doc({"doctype": dt, **values}).insert(set_name=name)
