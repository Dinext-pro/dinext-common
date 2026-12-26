"""Authorized matches for Desk suggestions and Global Search."""

from html import escape

import frappe
from frappe import _
from frappe.utils import getdate

from dinext_common.desk_search import search_settings
from dinext_common.desk_search.language import SearchQuery, fold

MAX_RESULTS = 100


def can_search(config):
	return bool(
		config
		and config.enabled
		and (frappe.session.user == "Administrator" or "Desk User" in frappe.get_roles())
	)


def queries(query, config):
	original = SearchQuery(query, search_settings.language(config))
	related = [
		SearchQuery(row.related_query, original.language, related=True)
		for row in config.get("related_terms") or []
		if not original.literal
		and not original.identifier
		and (fold(row.query) == fold(original.text) or original.inflected_in(row.query))
	]
	return [original, *related]


def search(query, source=None, from_date=None, to_date=None, *, limit=MAX_RESULTS, confirmed=False):
	config = search_settings.settings()
	if not can_search(config):
		return []
	if confirmed:
		# No inflections, term expansion or hidden follow-up requests to an embedding service.
		original = SearchQuery(query, ())
		if (
			not original.tokens
			or original.identifier
			or '"' in original.text
			or original.text.startswith(("#", "id:"))
			or any(t.startswith("-") for t in original.text.split())
		):
			return []
		matching_queries = [original]
	else:
		matching_queries = queries(query, config)
	if not matching_queries[0].tokens:
		return []
	from_date = getdate(from_date) if from_date else None
	to_date = getdate(to_date) if to_date else None
	results = []
	for method in search_settings.active(config, confirmed=confirmed):
		try:
			provider = frappe.get_attr(method)
			for position, variant in enumerate(matching_queries):
				for hit in provider(
					variant, source=source, date_from=from_date, date_to=to_date, limit=limit
				):
					if position:
						hit["score"] = 5
					results.append(hit)
		except Exception as exc:
			# Do not put query text, model payloads or credentials into diagnostics.
			frappe.logger("dinext_search").warning("Provider %s failed (%s)", method, type(exc).__name__)

	seen = set()
	visible = []
	for hit in sorted(results, key=lambda row: (row["score"], str(row.get("date") or "")), reverse=True):
		if (from_date or to_date) and not hit.get("date"):
			continue
		date = getdate(hit["date"]) if hit.get("date") else None
		if (from_date and date < from_date) or (to_date and date > to_date):
			continue
		identity = (hit["doctype"], hit["name"])
		if identity in seen:
			continue
		seen.add(identity)
		visible.append(hit)
		if len(visible) >= limit:
			break
	return visible


def awesomebar(query):
	from dinext_common.desk_search.desk_search import suggestions

	query = SearchQuery(query).text
	if len(query) < 2 or query.startswith("#"):
		return []
	return [
		{
			"label": escape(row["dinext_title"]),
			"value": row["dinext_path"],
			"description": escape(" · ".join(filter(None, [_(row["doctype"]), row["dinext_excerpt"]]))),
			"route": row["dinext_path"],
			"index": 90 - index,
		}
		for index, row in enumerate(suggestions(query))
	]
