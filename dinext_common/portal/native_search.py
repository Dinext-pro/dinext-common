"""Retrieve Russian word forms from Frappe's own Desk full-text index."""

from collections import defaultdict
from functools import lru_cache

import frappe
from frappe.desk.doctype.global_search_settings.global_search_settings import get_doctypes_for_global_search
from frappe.query_builder.functions import Match
from pypika import Criterion

from dinext_common.portal import search_settings
from dinext_common.portal.access import form_route, text
from dinext_common.portal.language import MAX_QUERY_LENGTH, RUSSIAN, SearchQuery, excerpt, inflections, words

BATCH_SIZE = 100


def allowed_types(doctype=""):
	"""Use the same site priorities and user scope as frappe.utils.global_search.search."""
	readable = set(frappe.get_user().get_can_read())
	return [
		dt for dt in get_doctypes_for_global_search()
		if dt in readable and (not doctype or dt == doctype)
	]


def russian_queries(value, language):
	if language != "ru" or not RUSSIAN.search(value):
		return []
	return [SearchQuery(part, language) for part in value[:MAX_QUERY_LENGTH].split("&") if part.strip()]


@lru_cache(maxsize=2048)
def _lookup_terms(word, prefix):
	variants = inflections(word)
	if not prefix:
		return variants
	# Frappe's MariaDB Match adds a wildcard. A shorter form of the same
	# lexeme already covers longer forms starting with it.
	terms = []
	for variant in sorted(variants, key=lambda v: (len(v), v)):
		if not variant.startswith(tuple(terms)):
			terms.append(variant)
	return tuple(terms)


def _condition(column, query):
	if query.literal or query.identifier:
		tokens = query.tokens
	else:
		tokens = [group[0] for group in query.groups]
	if not tokens:
		return None
	# Long words make more selective anchors. Check *all* terms against the
	# current readable fields below, including short ones omitted by FULLTEXT.
	anchors = [t for t in tokens if len(t) >= 4] or tokens
	groups = []
	for token in sorted(set(anchors), key=lambda t: (-len(t), t))[:3]:
		terms = (token,) if query.literal or query.identifier else _lookup_terms(token, frappe.db.db_type == "mariadb")
		groups.append(Criterion.any(Match(column).Against(term) for term in terms))
	return Criterion.all(groups)


def _candidates(types, queries):
	table = frappe.qb.Table("__global_search")
	conditions = [condition for query in queries if (condition := _condition(table.content, query)) is not None]
	if not conditions:
		return
	# Never select indexed content. It may predate a permission or data change.
	base = (
		frappe.qb.from_(table).select(table.doctype, table.name)
		.where(table.doctype.isin(types)).where(Criterion.any(conditions))
		.orderby(table.doctype, table.name).limit(BATCH_SIZE)
	)
	page = base
	while rows := page.run(as_dict=True):
		yield rows
		if len(rows) < BATCH_SIZE:
			break
		last = rows[-1]
		page = base.where(
			(table.doctype > last.doctype) | ((table.doctype == last.doctype) & (table.name > last.name))
		)


def _fields(doc):
	for df in doc.meta.get_global_search_fields():
		if df.fieldtype == "Password" or df.get("is_virtual"):
			continue
		if value := doc.get(df.fieldname):
			yield text(value)


def _visible_text(doc):
	# Frappe also clears denied table fields and fields on child rows.
	doc.apply_fieldlevel_read_permissions()
	yield from _fields(doc)
	for table in doc.meta.get_table_fields():
		for child in doc.get(table.fieldname) or []:
			if child.parent == doc.name and child.docstatus != 2:
				yield from _fields(child)


def _score(query, content, title=""):
	score = query.score(title, content)
	if score or query.literal or query.identifier:
		return score
	# Preserve type-ahead word prefixes, without accepting a mere common stem.
	if len(query.tokens) == 1 and any(word.startswith(query.tokens[0]) for word in words(content)):
		return 6
	return 0


def _project(doctype, name, queries, source):
	try:
		doc = frappe.get_doc(doctype, name)
		if not doc.has_permission("read"):
			return
		if doc.docstatus == 2 or doc.get("disabled") or (doc.meta.has_field("enabled") and not doc.get("enabled")):
			return
		values = list(_visible_text(doc))
		content = " ".join(values)
		title_field = source.title_field if source else doc.meta.get_title_field()
		title = text(doc.get(title_field)) if title_field else ""
		# Display the form title but only match it when Frappe indexes it.
		indexed_title = title if title in values else ""
		score, query = max(((_score(q, content, indexed_title), q) for q in queries), key=lambda item: item[0])
		if not score:
			return
		if source:
			if not title:
				return
			# A site may index keywords as well as prose. Keep the snippet
			# within the source's configured display fields.
			content = " ".join(text(doc.get(f)) for f in search_settings.lines(source.index_fields))
		return {
			"doctype": doctype, "name": doc.name, "title": title or doc.name,
			"summary": excerpt(content, query) if content != title else "",
			"score": score, "route": form_route(doctype, doc.name),
		}
	except (frappe.DoesNotExistError, frappe.PermissionError):
		return


def matches(queries, doctype, sources, exclude, limit):
	types = allowed_types(doctype)
	if not types or frappe.conf.disable_global_search:
		return []
	hits = []
	for page in _candidates(types, queries):
		names = defaultdict(list)
		for row in page:
			if (row.doctype, row.name) not in exclude:
				names[row.doctype].append(row.name)
		for dt in types:
			if dt not in names:
				continue
			source = sources.get(dt)
			filters = search_settings.publication_filters(source) if source else {}
			filters["name"] = ["in", names[dt]]
			try:
				visible = set(frappe.get_list(dt, filters=filters, pluck="name", limit=len(names[dt])))
			except frappe.PermissionError:
				continue
			for name in names[dt]:
				if name in visible and (hit := _project(dt, name, queries, source)):
					hits.append(hit)
		if len(hits) >= limit:
			break
	return hits
