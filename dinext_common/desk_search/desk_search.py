"""Add authorized word-form matches to Desk's ordinary Global Search response."""

from contextvars import ContextVar

import frappe
from frappe.utils import global_search

from dinext_common.desk_search import native_search, search, search_settings
from dinext_common.desk_search.language import MAX_QUERY_LENGTH, SearchQuery

CANDIDATE_LIMIT = 500

METHOD = "frappe.utils.global_search.search"
MAX_PAGE_SIZE = 100
_suggestion_links = ContextVar("dinext_suggestion_links", default=None)


def add_to_boot(bootinfo):
	bootinfo.dinext_global_search = search.can_search(search_settings.settings())
	# Frappe can suggest a retired report from Route History even after
	# removing its definition. Leave history and any customer report intact.
	links = bootinfo.get("frequently_visited_links") or []
	obsolete = "query-report/Portal Search"
	if any(link.get("route") == obsolete for link in links) and not frappe.db.exists(
		"Report", "Portal Search"
	):
		bootinfo.frequently_visited_links = [link for link in links if link.get("route") != obsolete]


def _row(hit):
	"""Keep the standard result fields and the link to the current source."""
	return frappe._dict(
		doctype=hit["doctype"],
		name=hit["name"],
		content="Title &&& " + hit["title"],
		rank=hit["score"],
		dinext_title=hit["title"],
		dinext_excerpt=hit["summary"],
		dinext_path=hit["route"],
	)


def suggestions(value):
	"""Use the same installed override chain, including any outer DMS filter."""
	if not search.can_search(search_settings.settings()):
		return []
	links = []
	token = _suggestion_links.set(links)
	try:
		method = frappe.get_attr(frappe.override_whitelisted_method(METHOD))
		rows = method(value, start=0, limit=20, doctype="")
	finally:
		_suggestion_links.reset(token)
	visible = [row for row in rows if row.get("dinext_path")] + links
	# Show a representative of each equally ranked type before repetitions.
	first, rest = {}, []
	for row in visible:
		key = (row["rank"], row["doctype"])
		if key in first:
			rest.append(row)
		else:
			first[key] = row
	return sorted([*first.values(), *rest], key=lambda row: row["rank"], reverse=True)[:7]


def _window_end(count):
	size = native_search.BATCH_SIZE
	return ((count + size - 1) // size) * size


def _page(queries, doctype, matches, start, limit):
	# DMS revisions have stricter display policies. Prefer their
	# authorized projection when both indexes found the same record.
	seen = {(hit["doctype"], hit["name"]) for hit in matches}
	links = set(seen)
	# Keep ranking windows stable across More requests. A higher-scoring
	# item in a later batch must not move an already displayed row.
	size = native_search.BATCH_SIZE
	other = native_search.matches(queries, doctype, seen, _window_end(start + limit))
	ordered = []
	for offset in range(0, max(len(matches), len(other)), size):
		window = matches[offset : offset + size] + other[offset : offset + size]
		ordered.extend(sorted(window, key=lambda hit: hit["score"], reverse=True))
	return [_row(hit) for hit in ordered[start : start + limit]], links


@frappe.whitelist()
def search_global(text: str, start: int = 0, limit: int = 20, doctype: str = ""):
	# This is an inner override. In particular, DMS wraps it to remove raw
	# managed Documents. A direct RPC must not bypass the site's outer handler.
	suggestion_links = _suggestion_links.get()
	if suggestion_links is None and frappe.form_dict.get("cmd") != METHOD:
		raise frappe.PermissionError
	config = search_settings.settings()
	if not config:
		return global_search.search(text, start=start, limit=limit, doctype=doctype)
	enabled = search.can_search(config)
	start = max(0, start)
	limit = min(MAX_PAGE_SIZE, max(1, limit))
	queries = []
	for part in text[:MAX_QUERY_LENGTH].split("&"):
		if part.strip():
			queries.extend(search.queries(part, config) if enabled else [SearchQuery(part, ())])
	if not queries:
		return []
	stop = min(_window_end(start + limit), CANDIDATE_LIMIT)
	matches = search.search(text, source=doctype or None, limit=stop) if enabled else []
	page, provider_keys = _page(queries, doctype, matches, start, limit)
	if not enabled:
		# Native clients expect indexed fields. Never return the cached index projection.
		for row in page:
			row.content = row.dinext_title + " ||| " + row.dinext_excerpt

	# Only registered providers return revision links. Ordinary ERPNext hits
	# stay in message and go through the site's outer permission filter.
	links = [row for row in page if (row["doctype"], row["name"]) in provider_keys]
	if links:
		if suggestion_links is not None:
			suggestion_links.extend(links)
		else:
			frappe.response["dinext_search_links"] = links
	return [row for row in page if (row["doctype"], row["name"]) not in provider_keys]


@frappe.whitelist(methods=["POST"])
def confirmed_results(text: str):
	"""Only the explicit Desk submit action invokes confirmed providers."""
	if frappe.conf.disable_global_search or len(text) > MAX_QUERY_LENGTH:
		return []
	return [_row(hit) for hit in search.search(text, confirmed=True, limit=20)]
