import frappe
from frappe.model.document import Document

from dinext_common.desk_search import search_settings


class FuzzySearchSettings(Document):
	@property
	def enabled_providers(self):
		"""Expose the text provider choices to providers using the previous API."""
		return "\n".join(search_settings.active(self))

	def onload(self):
		search_settings.populate(self)

	def validate(self):
		search_settings.populate(self, validate=True)

	def on_update(self):
		if search_settings.language(self.get_doc_before_save()) != search_settings.language(self):
			frappe.db.after_commit.add(lambda: search_settings.notify_indexes(force=True))
