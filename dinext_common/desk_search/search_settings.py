"""Discovery comes from installed applications. The site stores only administrator choices."""

import frappe
from frappe import _
from frappe.utils import cint, cstr

from dinext_common.desk_search.language import mode, profiles

SETTINGS = "Fuzzy Search Settings"


def settings():
	if not frappe.db.exists("DocType", SETTINGS, cache=True):
		return None
	return frappe.get_cached_doc(SETTINGS)


def registry():
	methods = frappe.get_hooks("portal_search_providers") or []
	metadata = {item["method"]: item for item in frappe.get_hooks("portal_search_provider_info") or []}
	return {name: metadata.get(name, {}) for name in dict.fromkeys(methods)}


def language(config):
	if not config or not config.enabled:
		return ()
	configured = profiles(tuple(row.language for row in config.get("language_profiles") or [] if row.enabled))
	# Older text providers recognize the single-language Russian profile by its code.
	return "ru" if configured == ("ru",) else configured


def lines(value):
	return list(dict.fromkeys(line.strip() for line in cstr(value).splitlines() if line.strip()))


def active(config, *, confirmed=False):
	if not config or not config.enabled:
		return []
	selected = {r.provider_id for r in config.get("providers") or [] if cint(r.enabled)}
	return [
		name
		for name, info in registry().items()
		if name in selected and bool(info.get("confirmed")) == confirmed
	]


def populate(doc, *, validate=False):
	selected = {}
	registered = registry()
	for row in doc.providers:
		if validate and (row.provider_id not in registered or row.provider_id in selected):
			frappe.throw(_("Select each installed search provider only once."))
		selected[row.provider_id] = row
	doc.set("providers", [])
	for name, info in registered.items():
		row = selected.get(name)
		enabled = cint(row.enabled) if row else 0
		state = {"status": "Ready" if enabled and doc.enabled else "Disabled"}
		if enabled and doc.enabled and info.get("health"):
			try:
				state = frappe.get_attr(info["health"])()
			except Exception:
				state = {"status": "Unavailable"}
		provider = doc.append("providers", row or {})
		provider.update(
			{
				"provider_id": name,
				"enabled": enabled,
				"provider_name": _(info.get("label") or name),
				"application": info.get("application") or name.split(".")[0],
				"search_mode": _(info.get("mode") or "Full Text"),
				"description": _(info.get("description") or ""),
				"status": _(state["status"]),
				"last_indexed": state.get("last_indexed"),
				"detail": state.get("detail"),
			}
		)
	seen = set()
	for row in doc.language_profiles:
		if validate and row.language in seen:
			frappe.throw(_("Select each language only once."))
		seen.add(row.language)
		row.search_mode = _(mode(row.language))


@frappe.whitelist(methods=["GET"])
def language_mode(language: str):
	frappe.only_for("System Manager")
	return _(mode(language))


def notify_indexes(*, force=False):
	# Catalog language support is independent of the provider's participation in Desk.
	for method in frappe.get_hooks("portal_search_rebuilders") or []:
		frappe.call(frappe.get_attr(method), force=force)


def rebuild():
	from frappe.desk.doctype.global_search_settings.global_search_settings import (
		get_doctypes_for_global_search,
	)
	from frappe.utils.global_search import rebuild_for_doctype, sync_global_search

	sync_global_search()
	for dt in get_doctypes_for_global_search():
		if frappe.db.exists("DocType", dt):
			rebuild_for_doctype(dt)
	notify_indexes(force=True)


@frappe.whitelist(methods=["POST"])
def rebuild_index():
	frappe.only_for("System Manager")
	frappe.enqueue("dinext_common.desk_search.search_settings.rebuild", queue="long", enqueue_after_commit=True)
