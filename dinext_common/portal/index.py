"""A private Whoosh index of configured portal records, used only for candidate retrieval."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import frappe
from filelock import FileLock
from frappe.search.full_text_search import FullTextSearch
from whoosh import index, query
from whoosh.analysis import RegexTokenizer
from whoosh.fields import ID, TEXT, Schema

from dinext_common.portal import search_settings
from dinext_common.portal.access import text
from dinext_common.portal.language import indexed_terms, words

CANDIDATE_LIMIT = 500


class PortalIndex(FullTextSearch):
	def __init__(self):
		super().__init__("portal-search")
		self.root = Path(frappe.get_site_path("private", "portal-search"))
		self.index_path = str(self.root)

	def get_schema(self):
		return Schema(
			key=ID(stored=True, unique=True),
			doctype=ID(stored=True),
			name=ID(stored=True),
			title=TEXT(analyzer=RegexTokenizer(), field_boost=4.0, phrase=True),
			content=TEXT(analyzer=RegexTokenizer(), phrase=True),
			lemmas=TEXT(analyzer=RegexTokenizer(), phrase=False),
		)

	def _pointer(self, config):
		sources = [
			(
				s.document_type, s.title_field, s.index_fields,
				s.publication_field, s.publication_value, s.date_field, s.published_from_field,
			)
			for s in config.sources
		]
		version = hashlib.sha256(frappe.as_json([1, config.language, sources]).encode()).hexdigest()[:16]
		return self.root / f"active-{version}"

	def get_active(self, config):
		try:
			generation = self._pointer(config).read_text().strip()
			if generation.startswith("gen-") and Path(generation).name == generation:
				return index.open_dir(str(self.root / generation))
		except (FileNotFoundError, index.EmptyIndexError):
			return None
		return None

	def lock(self):
		self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
		return FileLock(self.root / "writer.lock", timeout=120)

	def rebuild(self, config):
		pointer = self._pointer(config)
		with self.lock(), TemporaryDirectory(dir=self.root, prefix=".build-") as directory:
			writer = index.create_in(directory, self.schema).writer()
			try:
				for source in config.sources:
					for record in self._records(source):
						writer.add_document(**self._projection(source, record, config))
				writer.commit()
			except Exception:
				writer.cancel()
				raise
			generation = "gen-" + uuid4().hex
			Path(directory).rename(self.root / generation)
			previous = pointer.read_text().strip() if pointer.exists() else ""
			new_pointer = self.root / (generation + ".pointer")
			new_pointer.write_text(generation)
			new_pointer.replace(pointer)
			if previous:
				pointer.with_name(pointer.name + ".previous").write_text(previous)
		return generation

	def _records(self, source, name=None):
		filters = {"docstatus": ["<", 2], **search_settings.publication_filters(source, for_index=True)}
		if name:
			filters["name"] = name
		fields = list(dict.fromkeys(["name", source.title_field, *search_settings.lines(source.index_fields)]))
		start = 0
		while rows := frappe.get_all(
			source.document_type, filters=filters, fields=fields,
			order_by="name", start=start, page_length=500,
		):
			yield from rows
			start += len(rows)

	def _projection(self, source, record, config):
		title = text(record.get(source.title_field))
		content = " ".join(text(record.get(field)) for field in search_settings.lines(source.index_fields))
		return {
			"key": self._key(source.document_type, record.name),
			"doctype": source.document_type,
			"name": record.name,
			"title": " ".join(words(title)),
			"content": " ".join(words(content)),
			"lemmas": indexed_terms(f"{title} {content}", search_settings.language(config)),
		}

	@staticmethod
	def _key(doctype, name):
		return f"{doctype}\0{name}"

	def update(self, doctype, name, old_name=None):
		with self.lock():
			config = search_settings.settings()
			if not config or not config.enabled:
				return
			source = next((row for row in config.sources if row.document_type == doctype), None)
			active = self.get_active(config) if source else None
			if not active:
				return
			writer = active.writer()
			try:
				for identity in {name, old_name} - {None}:
					writer.delete_by_term("key", self._key(doctype, identity))
				if record := next(self._records(source, name), None):
					writer.add_document(**self._projection(source, record, config))
				writer.commit()
			except Exception:
				writer.cancel()
				raise

	def candidates(self, config, queries, doctype=None):
		active = self.get_active(config)
		if not active:
			return []
		for_query = []
		for search in queries:
			if not search.tokens:
				continue
			literal = query.Or(
				[query.Phrase("title", search.tokens, boost=8.0), query.Phrase("content", search.tokens, boost=4.0)]
			)
			if search.literal or search.identifier:
				for_query.append(literal)
			else:
				inflected = query.And([
					query.Or([query.Term("lemmas", term) for term in group])
					for group in search.groups
				])
				for_query.append(query.Or([literal, inflected]))
		if not for_query:
			return []
		expression = query.Or(for_query)
		if doctype:
			expression = query.And([expression, query.Term("doctype", doctype)])
		with active.searcher() as searcher:
			return [hit.fields() for hit in searcher.search(expression, limit=CANDIDATE_LIMIT)]


def rebuild():
	config = search_settings.settings()
	if config and config.enabled:
		generation = PortalIndex().rebuild(config)
		for method in frappe.get_hooks("portal_search_rebuilders"):
			frappe.get_attr(method)()
		return generation
	return None


def update_record(doctype, name, old_name=None):
	PortalIndex().update(doctype, name, old_name)
