import frappe
from frappe import _
from frappe.model.document import Document

from dinext_common.portal import news
from dinext_common.portal.news_setup import PENDING


class CorporateNewsCategory(Document):
	def validate(self):
		if not self.disabled and not news.is_eligible_owner(self.category_owner):
			frappe.throw(_("Choose an enabled Desk user with the Corporate News Category Owner role."))

	def on_update(self):
		from dinext_common.workflow_approval import engine
		from dinext_common.workflow_approval.lifecycle import is_engine_enabled

		if not self.has_value_changed("category_owner") and not self.has_value_changed("disabled"):
			return
		for name in frappe.get_all(news.ARTICLE, filters={"topic": self.name, "docstatus": 0}, pluck="name"):
			article = frappe.get_doc(news.ARTICLE, name, for_update=True)
			if article.docstatus != 0 or article.topic != self.name:
				continue
			article.db_set(
				"category_owner", None if self.disabled else self.category_owner, update_modified=False
			)
			if article.workflow_state == PENDING and is_engine_enabled():
				engine.reconcile_source(article, apply_automatic=False)
