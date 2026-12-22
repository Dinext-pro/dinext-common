"""Versioned dashboard exchange. Preview and apply use the same permission and dependency checks."""

import json

import frappe
from frappe import _
from frappe.desk.doctype.workspace.workspace import is_workspace_manager, last_sequence_id
from frappe.desk.utils import validate_route_conflict
from frappe.utils import cint

from . import layouts, shared_settings
from .composition import Dashboard, configuration, overlay
from .dependencies import MAX_BYTES, Dependencies, check, check_fields, text
from .permissions import require, with_roles
from .providers.records import RECORD_TYPES
from .providers.snapshot import capture
from .providers.widgets import LISTS
from .providers.workspace import native_widgets, stable
from .transfer_snapshot import native_ids, native_snapshot

FORMAT = "dinext-dashboard"
VERSION = 1
PAGE_FIELDS = {"name", "title", "icon", "indicator_color", "module", "parent_page", "restrict_to_domain"}
KEYS = {
	"format",
	"version",
	"workspace",
	"widgets",
	"snapshot",
	"defaults",
	"references",
	"dependencies",
	"requirements",
}


def authorize():
	require("System Manager" in frappe.get_roles())


def _object(pairs):
	check(len(pairs) == len(dict(pairs)))
	return dict(pairs)


def parse(raw):
	check(isinstance(raw, str) and len(raw.encode()) <= MAX_BYTES)
	data = json.loads(raw, object_pairs_hook=_object, parse_constant=lambda _: check(False))
	check(isinstance(data, dict) and set(data) - {"navigation"} == KEYS)
	check(data["format"] == FORMAT and type(data["version"]) is int and data["version"] == VERSION)
	page = data["workspace"]
	check(isinstance(page, dict) and type(page["public"]) is bool)
	check_fields({k: v for k, v in page.items() if k not in {"public", "roles"}}, PAGE_FIELDS)
	check(all(text(page.get(k)) for k in ("name", "title")))
	check(all(not page.get(k) or text(page[k]) for k in PAGE_FIELDS))
	check(isinstance(data["dependencies"], list) and len(data["dependencies"]) <= 1000)
	check(isinstance(data["requirements"], list) and len(data["requirements"]) <= 1500)
	for entry in data["requirements"]:
		check(isinstance(entry, dict) and set(entry) == {"doctype", "name"})
		check(text(entry["doctype"]) and isinstance(entry["name"], str) and len(entry["name"]) <= 1024)
	check(isinstance(data["references"], dict) and len(data["references"]) <= 1000)
	check(all(text(key) and text(value) for key, value in data["references"].items()))
	check(
		isinstance(page["roles"], list) and len(page["roles"]) <= 200 and all(text(r) for r in page["roles"])
	)
	for key in ("widgets", "defaults"):
		check(isinstance(data[key], dict) and len(data[key]) <= 1000)
		for name, values in data[key].items():
			check(layouts.KEY.fullmatch(name) and name not in layouts.RESERVED)
			layouts.validate(values)
	return data


def navigation(data, deps):
	"""Only site-specific source settings travel with a file. Never accept routes to editors or code."""
	settings = data.get("navigation", {})
	check(isinstance(settings, dict) and settings.keys() <= {"order", "roles", "widgets"})
	deps.role_list(settings.get("roles", []))
	order = settings.get("order", [])
	check(isinstance(order, list) and len(order) <= 1000)
	# Old exports may still name a card by its site-specific ID. Unknown IDs in
	# the ordering hint are ignored when the provider's rows are assembled.
	check(
		all(
			isinstance(key, str) and layouts.KEY.fullmatch(key) and key not in layouts.RESERVED
			for key in order
		)
	)
	changes = settings.get("widgets", {})
	check(isinstance(changes, dict) and changes.keys() <= data["defaults"].keys())
	for key, row in changes.items():
		check(
			isinstance(row, dict)
			and row.keys()
			<= {
				"kind",
				"title",
				"description",
				"icon",
				"target_type",
				"target",
				"roles",
				"disabled",
				"parent",
				"columns",
				"w",
				"limit",
				"list_sources",
			}
		)
		check(all(value is not None for value in row.values()))
		if "parent" in row:
			check(isinstance(row["parent"], str) and row["parent"] in data["defaults"])
		if "kind" in row:
			kind = row["kind"]
			check(kind in ("navigation", "section", "create", "recent", "frequent", *LISTS))
			if kind in ("navigation", "create"):
				check(text(row.get("target")) and row.get("parent"))
			if kind == "navigation":
				check(text(row.get("target_type")))
			if kind == "section":
				check(text(row.get("title")))
			if kind in LISTS:
				check(row.get("list_sources"))
		deps.widget(row)
	return settings


def export(workspace):
	authorize()
	context = Dashboard(workspace, shared=True, metadata_only=True)
	doc = frappe.get_doc("Workspace", workspace)
	page = {key: doc.get(key) for key in PAGE_FIELDS if doc.get(key)}
	page.update(public=bool(doc.public), roles=[item.role for item in doc.roles])
	deps = Dependencies(context, page["public"])
	deps.workspace(page)
	snapshot = context.baselines[workspace]
	if snapshot is None:
		snapshot = capture(workspace, context.registry)
	snapshot = native_snapshot(snapshot, deps)
	native = native_ids(snapshot)
	# Catalog and application widgets stay live on their source page. The defaults allow
	# a new page to retain these links without copying recent routes, lists or other data.
	defaults = {
		key: configuration(row)
		for key, row in context.defaults.items()
		if key not in native and with_roles(row.get("roles"))
	}
	data = {
		"format": FORMAT,
		"version": VERSION,
		"workspace": page,
		"widgets": {
			key: {k: v for k, v in row.items() if k != shared_settings.KEY}
			for key, row in context.layer.items()
		},
		"snapshot": snapshot,
		"defaults": defaults,
		"references": {},
		"dependencies": [],
	}
	migrated = layouts.navigation(context.shared_layouts[workspace])
	if migrated:
		data["navigation"] = {
			"order": [key for key in migrated.get("order", []) if key in defaults],
			"roles": migrated.get("roles", []),
			"widgets": {
				key: {**configuration(row), **{k: row[k] for k in layouts.SOURCE_FIELDS if k in row}}
				for key, row in migrated.get("widgets", {}).items()
				if key in defaults
			},
		}
		navigation(data, deps)
	resolve(data, deps, native, workspace)
	data["dependencies"] = list(deps.files.values())
	# Informational only. The destination derives the complete graph again from the file.
	data["requirements"] = [
		{"doctype": dt, "name": name} for dt, name in deps.rows if (dt, name) not in deps.files
	]
	if any(row["state"] == "missing" for row in deps.rows.values()):
		frappe.throw(_("Some dashboard sources are unavailable. Check widget access before exporting."))
	parse(json.dumps(data, ensure_ascii=False, allow_nan=False))
	return data


def resolve(data, deps, native, destination):
	"""Preserve sparse overrides on the original page and materialize provider defaults for copies."""
	context = deps.context
	origin = data["workspace"]["name"]
	overrides, defaults = data["widgets"], data["defaults"]
	identities = data["references"]
	mapping = {}
	expanded = set()
	combined = overlay(defaults, overrides)
	for key, row in combined.items():
		if row.get("removed"):
			continue
		kind = native.get(key)
		if not kind and not row.get("ref") and not row.get("preset"):
			if row.get("kind") in (*RECORD_TYPES, "shortcut", "quick_list", "navigation", "create", *LISTS):
				check(row.get("target") or (row.get("kind") in LISTS and row.get("list_sources")))
			if row.get("kind") == "card":
				check(row.get("links"))
		if row.get("parent"):
			check(row["parent"] != key and (row["parent"] in combined or row["parent"] in native))
		deps.widget({"kind": kind, **row} if kind and not row.get("preset") else row)
		check(row.get("kind") or row.get("preset") or row.get("ref") or kind)
		if kind and row.get("kind"):
			check(kind == row["kind"])
	# A preset may also reference a block on a Workspace.
	configs = [*defaults.values(), *overrides.values(), *deps.presets.values()]
	for row in configs:
		source, ref = row.get("source"), row.get("ref")
		if not source and not ref:
			continue
		check(text(source) and text(ref))
		if source == origin and ref in native:
			row["source"] = destination
			continue
		page = context.pages.get(source)
		if not page or (deps.public and not page.public):
			deps.status("Workspace", source, "missing")
			continue
		options = context.source(source)
		if ref.startswith("native-") and ref not in options and source not in expanded:
			# The lightweight catalog omits native charts, cards and HTML blocks. Ask Desk
			# for the referenced page once, with its usual record and access checks.
			expanded.add(source)
			options.update(
				{item["id"]: item for item in native_widgets(page, context.access, context.baselines[source])}
			)
		lookup = stable(source, ref)
		if deps.exporting:
			if identity := options.get(ref, {}).get("_identity"):
				identities[lookup] = identity
		elif identity := identities.get(lookup):
			check(text(identity))
			if options.get(ref, {}).get("_identity") != identity:
				matches = [key for key, item in options.items() if item.get("_identity") == identity]
				if len(matches) == 1:
					if source == origin:
						mapping[ref] = matches[0]
					ref = row["ref"] = matches[0]
				else:
					deps.status("Workspace", source + " / " + ref, "missing")
					continue
		if ref not in options or (row.get("kind") and options[ref]["kind"] != row["kind"]):
			deps.status("Workspace", source + " / " + ref, "missing")
		else:
			item = options[ref]
			if item.get("_inputs"):
				deps.widget({"list_sources": item["_inputs"]})
			if item.get("roles"):
				deps.role_list(item["roles"])
			deps.status("Workspace", source, "reuse")
	if deps.exporting:
		return
	# Ignore definitions that are unreachable, e.g. when a preset is reused locally.
	rows = overrides if origin == destination and context.managed else overlay(defaults, overrides)
	result = {}
	for key, row in rows.items():
		if row.get("parent") in mapping:
			row["parent"] = mapping[row["parent"]]
		mapped = mapping.get(key, key)
		check(mapped not in result)
		result[mapped] = row
	check(len(result) <= 1000)
	return result


class ImportPlan:
	def __init__(self, workspace, package, title, replace):
		self.replace = bool(cint(replace))
		self.data = data = parse(package)
		page = data["workspace"]
		public = page["public"]
		context = Dashboard(workspace, catalog_only=True, metadata_only=True)
		self.deps = deps = Dependencies(context, public, data["dependencies"])
		self.title = (title or page["title"]).strip()
		self.target = workspace
		self.issues = []
		version = ""
		if self.replace:
			require(context.manage)
			self.title = context.page.title
			if public != bool(context.page.public):
				self.issues.append(_("Shared and private dashboards cannot replace each other."))
			if context.managed and page["name"] != workspace:
				self.issues.append(_("An application dashboard can only be restored from its own export."))
			current = layouts.get_layout(workspace, layouts.PUBLIC)
			version = (
				str(frappe.db.get_value("Workspace", workspace, "modified")),
				str(current.modified) if current else "",
			)
		else:
			require(frappe.has_permission("Workspace", "create") and (not public or is_workspace_manager()))
			check(
				text(self.title)
				and len(self.title) <= 100
				and '"' not in self.title
				and "/" not in self.title
			)
			self.target = self.title if public else self.title + "-" + frappe.session.user
			if frappe.db.exists("Workspace", self.target) or self.target in context.registry.pages:
				self.issues.append(_("This Workspace already exists. Choose another title."))
			deps.workspace(page)
			if page["roles"] and not with_roles(page["roles"]):
				self.issues.append(_("You do not have a role required by this dashboard."))
		settings = navigation(data, deps)
		origin = page["name"]
		# Managed restores must resolve disabled and site-specific cards against the file's
		# definitions. A copy still follows the original Workspace's access checks.
		self.migrated = settings if self.replace and self.target == origin and "navigation" in data else None
		if origin == workspace and context.manage:
			context.shared = bool(context.page.public)
			if self.migrated is not None:
				context.shared_layouts[origin] = frappe._dict(definition=json.dumps({"navigation": settings}))
		self.snapshot = native_snapshot(data["snapshot"], deps)
		native = native_ids(self.snapshot)
		self.rows = resolve(data, deps, native, self.target)
		self.widget_count = (
			len(self.snapshot["blocks"])
			+ len((set(data["defaults"]) | set(data["widgets"])) - native.keys())
			- sum(1 for row in data["widgets"].values() if row.get("removed"))
		)
		self.revision = stable(
			package, workspace, self.target, self.replace, version, [deps.rows[k] for k in sorted(deps.rows)]
		)
		self.ready = not self.issues and all(row["state"] != "missing" for row in deps.rows.values())

	def preview(self):
		return {
			"title": self.title,
			"public": self.data["workspace"]["public"],
			"ready": self.ready,
			"revision": self.revision,
			"issues": self.issues,
			"dependencies": list(self.deps.rows.values()),
			"widgets": self.widget_count,
		}

	def create_workspace(self):
		page = self.data["workspace"]
		public = page["public"]
		validate_route_conflict("Workspace", self.title)
		doc = frappe.new_doc("Workspace")
		for field in PAGE_FIELDS - {"title", "name"}:
			doc.set(field, page.get(field))
		doc.title, doc.label = self.title, self.target
		doc.public, doc.for_user = int(public), "" if public else frappe.session.user
		doc.content = "[]"
		doc.sequence_id = last_sequence_id(doc) + 1
		doc.set("roles", [{"role": r} for r in page["roles"]])
		# Do not export a new public Workspace to a module on developer sites.
		previous = frappe.flags.in_import
		try:
			frappe.flags.in_import = True
			doc.insert()
		finally:
			frappe.flags.in_import = previous
		check(doc.name == self.target)

	def apply(self, revision, confirm):
		if self.replace and not cint(confirm):
			frappe.throw(_("Confirm replacement of the current dashboard."))
		layouts.check_revision(revision, self.revision)
		if not self.ready:
			frappe.throw(_("Resolve the dashboard import issues before continuing."))
		frappe.db.savepoint("dashboard_import")
		try:
			if not self.replace:
				self.create_workspace()
			self.deps.insert()
			layouts.write(
				self.target, layouts.PUBLIC, self.rows, baseline=self.snapshot, migrated=self.migrated
			)
		except Exception:
			frappe.db.rollback(save_point="dashboard_import")
			raise
		return {"workspace": self.target, "title": self.title, "public": self.data["workspace"]["public"]}


def plan(workspace, package, title, replace):
	authorize()
	try:
		return ImportPlan(workspace, package, title, replace)
	except (TypeError, KeyError, ValueError, AttributeError, RecursionError, OverflowError):
		frappe.throw(_("Invalid or unsupported dashboard file."))
