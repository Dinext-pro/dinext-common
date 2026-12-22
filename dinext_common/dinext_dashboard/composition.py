"""Compose a Workspace in the current request. Never cache a viewer's resolved data."""

import json
from collections import defaultdict

import frappe
from frappe import _
from frappe.desk.doctype.workspace.workspace import is_workspace_manager

from dinext_common.permission_checks import quiet_permission_checks

from . import layouts, restrictions, shared_settings
from .permissions import allowed_page, can_manage, require, visible_pages, with_roles
from .providers.access import HubAccess
from .providers.records import RECORD_TYPES, Records
from .providers.source_settings import describe_source
from .providers.widgets import resolve_data
from .providers.workspace import sources, stable
from .registry import BUILTINS, NATIVE, registry


def configuration(row):
	"""Allow copies and presets to contain settings only, never resolved server data."""
	return {
		key: value
		for key, value in row.items()
		if key in layouts.TEXT | layouts.NUMBERS.keys() | layouts.CHOICES.keys() | {"list_sources", "auto_height"}
	}


def overlay(base, updates):
	result = dict(base)
	for key, value in updates.items():
		original = base.get(key, {})
		if value.get("preset") and original.get("preset") != value["preset"]:
			# Linking an existing instance preserves its position, not its old defaults.
			original = {k: v for k, v in original.items() if k in layouts.PLACING | layouts.SHARED_FIELDS}
		result[key] = {**original, **value}
	return result


def preset_rows():
	docs = frappe.get_all(
		layouts.PRESET,
		filters={"scope_user": ["in", [layouts.PUBLIC, frappe.session.user]]},
		fields=["name", "scope_user", "title", "definition", "modified"],
	)
	if not docs:
		return
	by_preset = defaultdict(list)
	for row in frappe.get_all(
		"Has Role",
		filters={"parenttype": layouts.PRESET, "parent": ["in", [doc.name for doc in docs]]},
		fields=["parent", "role"],
		order_by="idx",
	):
		by_preset[row.parent].append(row.role)
	for doc in docs:
		roles = by_preset[doc.name]
		if not with_roles(roles):
			continue
		public = doc.scope_user == layouts.PUBLIC
		yield (
			doc.name,
			{
				"title": doc.title,
				"definition": json.loads(doc.definition),
				"public": public,
				"revision": str(doc.modified),
				"roles": roles,
				"editable": not public or is_workspace_manager(),
			},
		)


class Dashboard:
	def __init__(
		self,
		workspace,
		*,
		shared=False,
		recent=None,
		allow_native=False,
		catalog_only=False,
		metadata_only=False,
		include_source_settings=False,
		include_published_content=False,
	):
		self.pages = visible_pages()
		self.page = allowed_page(workspace, self.pages)
		self.registry = registry()
		self.access = HubAccess(self.pages)
		self.records = Records()
		self.recent = recent or []
		self.metadata_only = metadata_only
		self.include_source_settings = include_source_settings
		self.include_published_content = include_published_content
		self.manage = can_manage(self.page)
		require(not shared or self.manage)
		self.shared = bool(shared and self.page.public)
		self.scope = layouts.PUBLIC if shared or not self.page.public else frappe.session.user
		self.managed = workspace in self.registry.pages
		base = layouts.get_layout(workspace, layouts.PUBLIC)
		require(allow_native or self.managed or (base and base.enabled))
		personal = self.scope != layouts.PUBLIC and "System Manager" not in frappe.get_roles()
		self.restrictions = restrictions.values(base if personal else None)
		self.cache = {}
		self.shared_layouts = {workspace: base}
		self.baselines = {workspace: layouts.snapshot(base)}
		self.presets = {
			key: {"public": True, **p}
			for key, p in self.registry.presets.items()
			if with_roles(p.get("roles"))
		}
		self.presets.update(preset_rows())
		if catalog_only:
			return
		self.defaults = {key: {"id": key, "source": workspace, "ref": key} for key in self.source(workspace)}
		self.defaults.update({w["id"]: w for w in self.registry.pages.get(workspace, {}).get("widgets", [])})
		self.defaults = self.registry.apply(workspace, self.defaults.values())
		current = base
		if self.scope != layouts.PUBLIC:
			self.defaults = overlay(self.defaults, layouts.changes(base))
			current = layouts.get_layout(workspace, self.scope)
		self.saved = layouts.changes(current)
		self.layer, self.deferred = restrictions.split(self, self.saved)
		self.revision = stable(
			str(frappe.db.get_value("Workspace", workspace, "modified")),
			str(base.modified) if base else "",
			str(current.modified) if current else "",
			self.scope,
		)

	def source(self, name):
		if name not in self.cache:
			page = allowed_page(name, self.pages)
			if name not in self.shared_layouts:
				self.shared_layouts[name] = layouts.get_layout(name, layouts.PUBLIC)
				self.baselines[name] = layouts.snapshot(self.shared_layouts[name])
			self.cache[name] = sources(
				page,
				self.registry,
				self.access,
				self.baselines[name],
				metadata=self.metadata_only,
				layout=self.shared_layouts[name],
				edit=self.shared and name == self.page.name,
			)
		return self.cache[name]

	def expanded(self, row):
		"""Expand references first, applying the sparse local settings last."""
		if row.get("removed"):
			return
		if row.get("preset"):
			preset = self.presets.get(row["preset"])
			if not preset or (self.scope == layouts.PUBLIC and self.page.public and not preset.get("public")):
				return
			row = {**preset["definition"], **row}
		if row.get("ref") or row.get("source"):
			ref = self.source(row.get("source")).get(row.get("ref"))
			if not ref or (row.get("kind") and row["kind"] != ref["kind"]):
				return
			row = {**ref, **row}
		return row

	def resolve(self, row, *, editing=False, preview=False, retain_unavailable=False):
		original = row
		row = self.expanded(row)
		if not row or not (kind := row.get("kind")):
			return
		if "spacing" in row and kind != "section":
			return
		spec = self.registry.types.get(kind, {})
		if not spec and kind not in BUILTINS:
			return
		protected = bool(spec.get("configure_role"))
		legacy_allowed = True
		if protected:
			config = shared_settings.saved(original, kind)
			row = {**row, **{field: config[field] for field in shared_settings.FIELDS}}
			legacy_allowed = with_roles(config.get("legacy_roles"))
		content_allowed = legacy_allowed and with_roles(row.get("roles")) and with_roles(spec.get("roles"))
		visible = content_allowed and not row.get("disabled")
		if not content_allowed and editing and not self.metadata_only:
			return self.unavailable(row, spec)
		if not visible and not (editing or (protected and preview)):
			return
		if "list_sources" in row:
			if kind not in ("assigned", "liked", "attention"):
				return
			inputs = [v for v in row["list_sources"] if self.access.card_route("DocType", v["doctype"])]
			if not inputs:
				return self.unavailable(row, spec) if retain_unavailable else None
			row = {**row, "list_sources": inputs}
		if protected:
			# Draft options can change the audience and the date range. Load protected
			# content only from the published navigation or an undrafted editor request.
			settings_only = preview or self.metadata_only or (editing and not (visible and self.include_published_content))
			data = {"items": []} if settings_only else resolve_data(self, row)
		else:
			data = row.get("data")
		if kind in RECORD_TYPES and data is not None:
			target = data.get(kind + "_name")
			if target and target not in self.records.get(kind):
				return self.unavailable(row, spec) if retain_unavailable else None
		if not protected:
			if data is None or row.get("target") or row.get("links") or row.get("text"):
				data = resolve_data(self, row)
			elif kind in ("frequent", "recent") and row.get("limit") != 5:
				data = resolve_data(self, row)
		if data is None:
			return self.unavailable(row, spec) if retain_unavailable else None
		if kind == "card" and row.get("links"):
			# Do not expose the text of filtered links in the settings dialog.
			row["links"] = "\n".join(
				"|".join((item["link_type"], item.get("url") or item["link_to"], item["label"]))
				for item in data["links"]
			)
		if "items" in data and row.get("limit"):
			data = {**data, "items": data["items"][: row["limit"]]}
		result = {
			**configuration(row),
			"app": row.get("app"),
			"data": data,
			"title": row.get("title") or self.title(row),
		}
		if protected:
			if shared_settings.can_configure(self, spec):
				result.update(roles=row["roles"], disabled=row["disabled"], legacy_roles=config.get("legacy_roles"))
			else:
				result.pop("options", None)
		if not protected and self.include_source_settings and (row.get("ref") or row.get("preset") or kind in RECORD_TYPES):
			if settings := describe_source(row, data):
				result["source_settings"] = settings
		return result

	def unavailable(self, row, spec):
		# A shared editor can configure the tile without receiving its widget data.
		result = configuration(row)
		for field in ("text", "links", "list_sources"):
			result.pop(field, None)
		result.update(unavailable=True, title=row.get("title") or self.title(row))
		if spec.get("configure_role"):
			if shared_settings.can_configure(self, spec):
				result.update({field: row[field] for field in ("roles", "disabled") if field in row})
			else:
				result.pop("options", None)
		return result

	def title(self, row):
		kind, target = row["kind"], row.get("target")
		if kind in RECORD_TYPES and target:
			record = self.records.get(kind).get(target)
			if record:
				return _(record.label or record.title or target)
		page = self.registry.pages.get(self.page.name, {})
		defaults = page.get("catalog_defaults", {}).get(kind, {})
		return target or defaults.get("title") or _(BUILTINS.get(kind, kind))

	def safe(self, row, *, editing=False, preview=False, retain_unavailable=False):
		with quiet_permission_checks():
			try:
				return self.resolve(row, editing=editing, preview=preview, retain_unavailable=retain_unavailable)
			except (frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError, ValueError):
				return None

	def widgets(self, layer, vacancies=None):
		rows = {}
		for key, config in overlay(self.defaults, layer).items():
			retained = self.shared and not self.metadata_only and (key in self.defaults or key in self.saved)
			row = self.safe(config, editing=self.shared, retain_unavailable=retained)
			if not row and vacancies is not None and not config.get("removed"):
				with quiet_permission_checks():
					try:
						placement = self.expanded(config) or config
					except (frappe.PermissionError, frappe.DoesNotExistError):
						placement = config
				bounds = {field: placement.get(field) for field in ("x", "y", "w", "h")}
				if all(value is not None for value in bounds.values()):
					vacancies.append({**bounds, "parent": placement.get("parent") or None})
			if row:
				protected = self.registry.types.get(row["kind"], {}).get("configure_role")
				if (
					self.restrictions.lock_layout
					and key in layer
					and (key not in self.defaults or {"preset", "ref", "source"}.intersection(layer[key]))
				):
					# A linked preset or a replacement source can supply its own placement.
					shared = self.safe(self.defaults.get(key, {})) or {}
					for field in restrictions.PLACEMENT:
						if field in shared:
							row[field] = shared[field]
						else:
							row.pop(field, None)
				if self.shared and not protected:
					source = self.cache.get(config.get("source"), {}).get(config.get("ref"), {})
					row["roles"] = config.get("roles", source.get("roles", []))
					row["disabled"] = config.get("disabled", source.get("disabled", False))
					if source.get("_inputs") and not config.get("target"):
						row["list_sources"] = config.get("list_sources", source["_inputs"])
				if row.get("unavailable"):
					config = {k: v for k, v in config.items() if k not in ("text", "links", "list_sources")}
				if "list_sources" in config:
					config = {**config, "list_sources": row["list_sources"]}
				if not self.shared:
					config = {k: v for k, v in config.items() if k not in layouts.SHARED_FIELDS}
				if protected:
					config = {
						**shared_settings.appearance(config),
						**{field: row[field] for field in shared_settings.FIELDS if field in row},
					}
				if "links" in config:
					config = {**config, "links": row["links"]}
				rows[key] = {
					**row,
					"id": key,
					"changed": key in layer,
					"settings": {
						**configuration(config),
						**{k: config[k] for k in layouts.SHARED_FIELDS if k in config},
					},
					"can_reset": key in self.defaults and key in layer,
					"positioned": bool({"x", "y"} & layer.get(key, {}).keys()),
				}
				if row["kind"] == "section":
					rows[key]["inherit_spacing"] = "spacing" not in layer.get(key, {})
		parents = {row.get("parent") for row in rows.values()}
		return {
			key: row
			for key, row in rows.items()
			if self.shared
			or not (key.startswith("section-") and row["kind"] == "section" and key not in parents)
			if not row.get("parent")
			or (row["kind"] != "section" and rows.get(row["parent"], {}).get("kind") == "section")
		}

	def apply(self, patch, reset=False, vacancies=None):
		require(isinstance(patch, dict) and len(patch) <= 500)
		require(not reset or restrictions.can_reset(self))
		for change in patch.values():
			if not isinstance(change, dict):
				continue
			require(self.shared or not layouts.SHARED_FIELDS.intersection(change))
			if change.get("roles"):
				layouts.validate({"roles": change["roles"]})
				require(all(frappe.db.exists("Role", r) for r in change["roles"]))
			if change.get("list_sources"):
				from .providers.widgets import filters

				layouts.validate_sources(change["list_sources"])
				for entry in change["list_sources"]:
					require(self.access.card_route("DocType", entry["doctype"]))
					filters(json.dumps(entry.get("filters", [])), entry["doctype"])
		layer = layouts.merge({} if reset else self.layer, patch)
		require(len(layer) <= 1000)
		for key, change in patch.items():
			if not change or change.get("removed") or key not in layer:
				continue
			fields = set(shared_settings.FIELDS).intersection(change)
			if not fields and shared_settings.KEY not in layer[key]:
				continue
			config = overlay(self.defaults, {key: layer[key]})[key]
			try:
				with quiet_permission_checks():
					row = self.expanded(config)
			except (frappe.PermissionError, frappe.DoesNotExistError, frappe.ValidationError, ValueError):
				continue  # The usual widget access check below rejects unavailable targets.
			kind = (row or {}).get("kind")
			spec = self.registry.types.get(kind, {})
			if not spec.get("configure_role"):
				layer[key].pop(shared_settings.KEY, None)
				continue
			if fields:
				require(shared_settings.can_configure(self, spec))
				previous = shared_settings.saved(config, kind)
				layer[key][shared_settings.KEY] = shared_settings.update(spec, previous, change)
				for field in shared_settings.FIELDS:
					layer[key].pop(field, None)
		after = self.widgets(layer, vacancies)
		restricted = any(self.restrictions.values())
		if patch or (reset and restricted):
			before = self.widgets(self.layer)
			if restricted:
				restrictions.validate(self, patch, before, after)
			for key, values in patch.items():
				if key in self.defaults or key in self.layer:
					require(key in before or self.layer.get(key, {}).get("removed"))
				else:
					require(key.startswith("user-"))
				if values is not None and not values.get("removed"):
					require(key in after)
					require("spacing" not in values or after[key]["kind"] == "section")
					require(
						not values.get("list_sources")
						or after[key]["kind"] in ("assigned", "liked", "attention")
					)
					require(not values.get("kind") or after[key]["kind"] == values["kind"])
		return layer, after

	def describe(self, patch, reset=False):
		vacancies = []
		layer, widgets = self.apply(patch, reset, None if self.shared else vacancies)
		page_settings = self.registry.pages.get(self.page.name, {})
		default_geometry = not any(
			{"x", "y", "w", "h", "parent", "auto_height"}.intersection(change)
			for changes in (layer, layouts.changes(self.shared_layouts.get(self.page.name)))
			for change in changes.values()
			if change
		)
		return {
			"widgets": list(widgets.values()),
			"vacancies": vacancies,
			"revision": self.revision,
			"restrictions": self.restrictions,
			"can_reset": restrictions.can_reset(self),
			"manage": self.manage,
			"can_restrict": restrictions.can_configure(self.page),
			"managed": self.managed,
			"landmarks": page_settings.get("landmarks", {}),
			"mobile_navigation_columns": page_settings.get("mobile_navigation_columns"),
			"mobile_fit_content": bool(page_settings.get("mobile_fit_content")),
			"compact_cards": bool(page_settings.get("compact_cards")),
			"fit_default_rows": bool(page_settings.get("fit_default_rows") and default_geometry),
			"compact_default_gaps": bool(page_settings.get("compact_default_gaps") and default_geometry),
			"changed": bool(layer),
			"public": self.page.public,
			"types": self.types(),
			"appearance": layouts.CHOICES,
			"publish": is_workspace_manager(),
		}

	def types(self):
		types = {
			kind: {
				"label": _(label),
				"category": "Workspace" if kind in NATIVE else "Dinext",
				"native": kind in NATIVE,
				"target_doctype": RECORD_TYPES.get(kind),
			}
			for kind, label in BUILTINS.items()
		}
		for kind, spec in self.registry.types.items():
			if with_roles(spec.get("roles")):
				types[kind] = {
					k: spec[k] for k in ("label", "asset", "fields", "app", "category") if k in spec
				}
				if spec.get("configure_role"):
					allowed = shared_settings.can_configure(self, spec)
					types[kind].update(shared_settings=True, can_configure=allowed)
					if not allowed:
						types[kind].pop("fields", None)
		catalog_defaults = self.registry.pages.get(self.page.name, {}).get("catalog_defaults", {})
		for kind, defaults in catalog_defaults.items():
			if kind in types:
				types[kind]["defaults"] = defaults
		return types

	def catalog(self, source=None, *, include_records=True):
		if source:
			allowed_page(source, self.pages)
			names = [source]
			entries = []
		else:
			names = list(self.pages)
			entries = list(self.records.entries()) if include_records else []
			for kind, spec in self.registry.types.items():
				if not spec.get("catalog") or not with_roles(spec.get("roles")):
					continue
				for item in frappe.get_attr(spec["catalog"])(workspace=self.page.name):
					definition = {**item["definition"], "kind": kind}
					layouts.validate(definition)
					entries.append(
						{
							"kind": kind,
							"title": item["title"],
							"description": item.get("description"),
							"category": spec.get("category"),
							"app": spec.get("app"),
							"module": item.get("module"),
							"definition": definition,
						}
					)
		snapshots = {
			record.workspace: record
			for record in frappe.get_all(
				layouts.LAYOUT,
				filters={"scope_user": layouts.PUBLIC, "workspace": ["in", names]},
				fields=["workspace", "definition"],
			)
		}
		for name in names:
			page = self.pages[name]
			if self.scope == layouts.PUBLIC and self.page.public and not page.public:
				continue
			try:
				with quiet_permission_checks():
					allowed_page(name, self.pages)
					doc = snapshots.get(name)
					items = sources(
						page,
						self.registry,
						self.access,
						layouts.snapshot(doc),
						layout=doc,
						metadata=not source,
					)
			except frappe.PermissionError:
				continue
			for row in items.values():
				kind = row["kind"]
				if kind == "section" or (not source and kind in RECORD_TYPES):
					continue
				if kind in RECORD_TYPES:
					target = row["data"].get(kind + "_name")
					if target and target not in self.records.get(kind):
						continue
				if kind not in BUILTINS and not self.safe(row):
					continue
				module = page.get("module")
				entries.append(
					{
						"title": row.get("title") or self.title(row),
						"description": row.get("description"),
						"app": row.get("app")
						or frappe.local.module_app.get(frappe.scrub(module or ""))
						or ("frappe" if kind in NATIVE else "dinext_common"),
						"module": module,
						"workspace": name,
						"category": _(name),
						"kind": kind,
						"definition": {"ref": row["id"], "source": name},
					}
				)
		if source:
			return entries
		for key, preset in self.presets.items():
			if self.scope == layouts.PUBLIC and self.page.public and not preset.get("public"):
				continue
			definition = preset["definition"]
			protected = bool(self.registry.types.get(definition.get("kind"), {}).get("configure_role"))
			if protected and not self.shared:
				continue
			row = self.safe(definition, preview=protected)
			if row:
				entries.append(
					{
						"title": preset["title"],
						"description": row.get("description"),
						"category": _("Shared") if preset.get("public") else _("Private"),
						"kind": row["kind"],
						"app": preset.get("app"),
						"definition": {"preset": key},
						"edit": {k: preset.get(k) for k in ("title", "roles", "revision", "public")}
						if preset.get("editable")
						else None,
					}
				)
		return entries
