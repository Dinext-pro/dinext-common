"""Add authorized word-form matches to Desk's ordinary Global Search response."""

import frappe
from frappe.utils import global_search

from dinext_common.portal import search, search_settings
from dinext_common.portal.index import CANDIDATE_LIMIT

METHOD = "frappe.utils.global_search.search"
MAX_PAGE_SIZE = 100


def add_to_boot(bootinfo):
	bootinfo.dinext_global_search = search.can_search(search_settings.settings())
	# Frappe can suggest a retired report from Route History even after
	# removing its definition. Leave history and any customer report intact.
	links = bootinfo.get("frequently_visited_links") or []
	obsolete = "query-report/Portal Search"
	if any(link.get("route") == obsolete for link in links) and not frappe.db.exists("Report", "Portal Search"):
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


def _merge(matches, native, sources, start, limit):
	# A raw index row for a configured source can contain an unpublished
	# headline or a field that the reader cannot see. Only use fresh projections.
	seen = set()
	page = []
	for row in [*map(_row, matches), *(r for r in native if r["doctype"] not in sources)]:
		key = (row["doctype"], row["name"])
		if key in seen:
			continue
		seen.add(key)
		if len(seen) > start:
			page.append(row)
		if len(page) == limit:
			break
	return page


@frappe.whitelist()
def search_global(text: str, start: int = 0, limit: int = 20, doctype: str = ""):
	# This is an inner override. In particular, DMS wraps it to remove raw
	# managed Documents. A direct RPC must not bypass the site's outer handler.
	if frappe.form_dict.get("cmd") != METHOD:
		raise frappe.PermissionError
	config = search_settings.settings()
	if not search.can_search(config):
		return global_search.search(text, start=start, limit=limit, doctype=doctype)

	start = max(0, start)
	limit = min(MAX_PAGE_SIZE, max(1, limit))
	sources = {row.document_type for row in config.sources}
	# Desk fetches a mixed first page, then asks for more of one DocType.
	# Always page after authorization, never from unverified candidate counts.
	stop = min(start + limit, CANDIDATE_LIMIT)
	matches = search.search(text, source=doctype or None, limit=stop)
	if doctype in sources:
		return [_row(hit) for hit in matches[start : start + limit]]

	# Keep pagination for unrelated ERPNext groups independent of the number
	# of hits from the language index. Avoid offset-sized database reads.
	native_start = max(0, start - len(matches))
	native = global_search.search(text, start=native_start, limit=limit, doctype=doctype)
	page = _merge(matches, native, sources, start - native_start, limit)
	# Provider links (e.g. a permitted DMS revision) are not raw Form records.
	# Return them in this same RPC without feeding them to the Document index.
	links = [row for row in page if row.get("dinext_path") and row["doctype"] not in sources]
	if links:
		frappe.response["dinext_search_links"] = links
	return [row for row in page if not row.get("dinext_path") or row["doctype"] in sources]
