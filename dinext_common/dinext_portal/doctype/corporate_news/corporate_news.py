import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime

from dinext_common.portal import news, news_cover
from dinext_common.portal.news_setup import APPROVED, CANCELLED, DRAFT, PENDING, REVISION, STATE_FIELD


class CorporateNews(Document):
	def insert(self, *args, **kwargs):
		from dinext_common.workflow_approval.api import _round_error_response

		# An empty company is an explicit audience and takes precedence over user defaults.
		self.company = self.get("company") or ""
		with _round_error_response():
			return super().insert(*args, **kwargs)

	def onload(self):
		self.set_onload(
			"record_openings", bool(frappe.db.get_single_value("Publication Settings", "record_openings"))
		)
		if self.docstatus == 1 and self.cover_image:
			self.set_onload("cover_url", news_cover.urls_for([self]).get(self.name))
		self.set_onload(
			"corporate_news_can_rate",
			news.is_published(self)
			and (frappe.has_permission(news.RATING, "create") or frappe.has_permission(news.RATING, "write")),
		)

	def before_validate(self):
		self.category_owner = news.category_owner(self.topic, active_only=True)

	def validate(self):
		if (
			self.publish_until
			and self.published_on
			and get_datetime(self.publish_until) <= get_datetime(self.published_on)
		):
			frappe.throw(_("The publication end must be later than its start."))
		before = self.get_doc_before_save()
		if self.topic and (not before or before.topic != self.topic):
			if frappe.db.get_value(news.CATEGORY, self.topic, "disabled"):
				frappe.throw(_("Select an active news category."))
		if self.publication_kind and (not before or before.publication_kind != self.publication_kind):
			if frappe.db.get_value("Publication Kind", self.publication_kind, "disabled"):
				frappe.throw(_("Select an active publication kind."))
		if before and before.workflow_state == PENDING:
			fields = (
				"headline",
				"subtitle",
				"cover_image",
				"background_color",
				"topic",
				"publication_kind",
				"priority",
				"published_on",
				"publish_until",
				"urgent_until",
				"urgent_audience",
				"pinned",
				"article",
				"search_terms",
				"rating_visibility",
			)
			company_changed = (self.get("company") or "") != (before.get("company") or "")
			if company_changed or any(self.get(field) != before.get(field) for field in fields):
				frappe.throw(_("Return the news for revision before changing it."))
		if self.cover_image and (not before or self.cover_image != before.cover_image):
			news_cover.validate_article_cover(self)
		if self.background_color and not re.fullmatch(r"#[0-9a-fA-F]{6}", self.background_color):
			frappe.throw(_("Choose a background color in #RRGGBB format."))
		if self.workflow_state == PENDING and not self.category_owner:
			frappe.throw(
				_("Select an active news category with an available owner before requesting approval.")
			)

	def before_submit(self):
		from dinext_common.workflow_approval.scenarios.compat import is_authorized_finalization

		owner = news.category_owner(self.topic, active_only=True, for_update=True)
		user = frappe.session.user
		if user != owner:
			frappe.throw(_("Only the current category owner can approve this news."), frappe.PermissionError)
		if not (
			is_authorized_finalization(self, user=user)
			or frappe.flags.get("dinext_news_native_approval") == self.name
		):
			frappe.throw(_("Submit this news using its approval workflow."), frappe.PermissionError)

	def before_cancel(self):
		user = frappe.session.user
		if user != "Administrator" and news.category_owner(self.topic, for_update=True) != user:
			frappe.throw(_("Only the current category owner can withdraw this news."), frappe.PermissionError)
		if self.get(STATE_FIELD) == APPROVED:
			self.set(STATE_FIELD, CANCELLED)

	def before_update_after_submit(self):
		before = self.get_doc_before_save()
		if before and before.get(STATE_FIELD) != self.get(STATE_FIELD):
			frappe.throw(_("Change the news state using its workflow."), frappe.PermissionError)


def request_guard(doc, method=None):
	"""Give an author a useful error when an unavailable owner blocks a review."""
	if doc.get(STATE_FIELD) not in {None, "", DRAFT, REVISION}:
		return
	if not news.category_owner(doc.topic, active_only=True):
		frappe.throw(_("Select an active news category with an available owner before requesting approval."))
