"""Authorized matches for Desk suggestions and Global Search."""

from html import escape

import frappe
from frappe import _
from frappe.utils import getdate

from dinext_common.portal import search_settings
from dinext_common.portal.access import eligible_record, form_route, readable_fields, text
from dinext_common.portal.index import PortalIndex
from dinext_common.portal.language import SearchQuery, excerpt, fold

MAX_RESULTS = 100


def can_search(config):
	return bool(
		config and config.enabled
		and (frappe.session.user == "Administrator" or "Desk User" in frappe.get_roles())
	)


def queries(query, config):
	original = SearchQuery(query, search_settings.language(config))
	related = [
		SearchQuery(row.related_query, original.language)
		for row in config.related_terms
		if not original.literal and not original.identifier and (
			fold(row.query) == fold(original.text) or original.inflected_in(row.query)
		)
	]
	return [original, *related]


def _local_hit(source, identity, matching_queries):
	if not frappe.has_permission(source.document_type, "read"):
		return None
	allowed_fields = readable_fields(source.document_type)
	if source.title_field not in allowed_fields:
		return None
	record = eligible_record(source.document_type, identity, search_settings.publication_filters(source))
	if not record:
		return None
	title = text(record.get(source.title_field))
	content = " ".join(
		text(record.get(field))
		for field in search_settings.lines(source.index_fields)
		if field in allowed_fields
	)
	for rank, query in enumerate(matching_queries):
		score = query.score(title, content)
		if score:
			date_field = source.date_field if source.date_field in allowed_fields else "modified"
			return {
				"title": title,
				"source": source.document_type,
				"doctype": source.document_type,
				"name": record.name,
				"route": form_route(record.doctype, record.name),
				"summary": excerpt(content, query) if content else "",
				"date": record.get(date_field) or record.modified,
				"score": score if rank == 0 else 5,
			}
	return None


def search(query, source=None, from_date=None, to_date=None, *, limit=MAX_RESULTS):
	config = search_settings.settings()
	if not can_search(config):
		return []
	matching_queries = queries(query, config)
	if not matching_queries[0].tokens:
		return []
	from_date = getdate(from_date) if from_date else None
	to_date = getdate(to_date) if to_date else None
	sources = {row.document_type: row for row in config.sources}
	candidates = PortalIndex().candidates(config, matching_queries, source if source else None)
	results = []
	for candidate in candidates:
		registered = sources.get(candidate["doctype"])
		if registered and (hit := _local_hit(registered, candidate["name"], matching_queries)):
			results.append(hit)

	for method in search_settings.lines(config.enabled_providers):
		if method not in search_settings.providers():
			continue
		provider = frappe.get_attr(method)
		for position, variant in enumerate(matching_queries):
			for hit in provider(variant, source=source, date_from=from_date, date_to=to_date, limit=limit):
				if position:
					hit["score"] = 5
				results.append(hit)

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
	from dinext_common.portal.desk_search import suggestions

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
