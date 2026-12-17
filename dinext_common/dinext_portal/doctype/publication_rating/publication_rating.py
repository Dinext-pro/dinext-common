from frappe.model.document import Document

from dinext_common.portal import news


class PublicationRating(Document):
	def onload(self):
		if article := news._article_for_feedback(self.publication):
			self.set_onload("corporate_news_rating_visibility", article.rating_visibility)

	def validate(self):
		news.validate_rating(self)


def on_doctype_update():
	import frappe

	frappe.db.add_unique(news.RATING, ["publication", "owner"], "unique_publication_evaluator")
