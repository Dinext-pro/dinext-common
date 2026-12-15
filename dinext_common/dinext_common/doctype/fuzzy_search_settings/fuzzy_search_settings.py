import frappe
from frappe.model.document import Document

from dinext_common.portal import search_settings


class FuzzySearchSettings(Document):
	def onload(self):
		search_settings.populate(self)

	def validate(self):
		search_settings.populate(self, validate=True)

	def on_update(self):
		if search_settings.language(self.get_doc_before_save()) != search_settings.language(self):
			frappe.db.after_commit.add(lambda: search_settings.notify_indexes(force=True))
