"""Keep the standard Comment form and enforce visibility for news discussions."""

import frappe
from frappe import _
from frappe.core.doctype.comment.comment import Comment
from frappe.desk.form import load
from frappe.desk.notifications import extract_mentions
from frappe.utils import markdown

from dinext_common.document_follow import _CommentVisibility
from dinext_common.portal import news


def _can_read_article(name, user):
	return bool(name and news._can_read_article(news._article_for_feedback(name), user))


def _comments(name, user):
	if not _can_read_article(name, user):
		raise frappe.PermissionError
	rows = frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": news.ARTICLE,
			"reference_name": name,
			"comment_type": "Comment",
		},
		fields="*",
		order_by="creation asc",
	)
	visibility = _CommentVisibility(news.ARTICLE, name, user, rows)
	return [row for row in rows if visibility.allows(row.name)]


def _root_comments(name):
	rows = [row for row in _comments(name, frappe.session.user) if not row.get("custom_reply_to")]
	for row in rows:
		row["custom_reply_to"] = None
		row.content = markdown(row.content)
	return rows


def _clean_docinfo(name):
	info = frappe.response.get("docinfo")
	if not info:
		return
	info.comments = _root_comments(name)
	user = frappe.session.user
	article = frappe.get_doc(news.ARTICLE, name)
	if article.docstatus == 1 and info.permissions.get("cancel"):
		info.permissions["cancel"] = int(frappe.has_permission(ptype="cancel", doc=article, user=user))
	if not news.manages_article(article, user):
		for key in (
			"workflow_logs",
			"info_logs",
			"versions",
			"communications",
			"automated_messages",
			"assignment_logs",
			"attachment_logs",
			"like_logs",
			"views",
			"shared",
			"assignments",
			"additional_timeline_content",
		):
			info[key] = []


@frappe.whitelist()
def getdoc(doctype, name):
	if doctype == "Report":
		from dinext_common.portal import news_reports
		from dinext_common.portal.cabinets import absences

		if name == absences.REPORT and not frappe.has_permission("Report", "read", doc=name):
			return absences.report_metadata()
		if name in news_reports.REPORTS and not frappe.has_permission("Report", "read", doc=name):
			return news_reports.report_metadata(name)
	if doctype != news.ARTICLE:
		from dinext_common.infosec.report_access import get_report_document

		if doctype == "Report":
			from dinext_common.portal import attendance

			if attendance.is_attendance_report(name) and not frappe.has_permission("Report", "read", doc=name):
				return attendance.report_metadata(name)
		return get_report_document(doctype, name)
	from dinext_common.portal.publication_catalog import translate_response_kind_titles

	result = load.getdoc(doctype, name)
	translate_response_kind_titles()
	_clean_docinfo(name)
	return result


@frappe.whitelist()
def get_docinfo(doc=None, doctype=None, name=None):
	if doc:
		identity = frappe.parse_json(doc)
		if not isinstance(identity, dict) or not identity.get("doctype") or not identity.get("name"):
			raise frappe.PermissionError
		doctype, name = identity.get("doctype"), identity.get("name")
	result = load.get_docinfo(doctype=doctype, name=name)
	if doctype == news.ARTICLE:
		_clean_docinfo(name)
	return result


@frappe.whitelist()
def get_all_replies(reference_doctype, reference_name):
	if reference_doctype != news.ARTICLE:
		from frappe_comment_xt.overrides.whitelist.comment import get_all_replies as core_replies

		return core_replies(reference_doctype, reference_name)
	# Comment Xt loads replies during the form render, before Desk saves a new article.
	draft_prefix = f"new-{news.ARTICLE.lower().replace(' ', '-')}-"
	if (
		isinstance(reference_name, str)
		and reference_name.startswith(draft_prefix)
		and not frappe.db.exists(news.ARTICLE, reference_name)
		and frappe.has_permission(news.ARTICLE, "create")
	):
		return {}

	replies = {}
	for row in _comments(reference_name, frappe.session.user):
		if parent := row.get("custom_reply_to"):
			replies.setdefault(parent, []).append(row)
	return replies


def comment_permission(doc, ptype=None, user=None, **kwargs):
	if doc.reference_doctype != news.ARTICLE or not doc.name:
		return None
	user = user or frappe.session.user
	if user == "Administrator":
		return None
	if not _can_read_article(doc.reference_name, user):
		return False
	if doc.comment_type != "Comment":
		article = news._article_for_feedback(doc.reference_name)
		return None if news.manages_article(article, user) else False
	visibility = _CommentVisibility(news.ARTICLE, doc.reference_name, user, [])
	return None if visibility.allows(doc.name) else False


def comment_query(user=None, doctype=None):
	if (user or frappe.session.user) == "Administrator":
		return ""
	# The generic list has no parent context for threaded visibility.
	return (
		"(`tabComment`.`reference_doctype` IS NULL OR `tabComment`.`reference_doctype` != 'Corporate News')"
	)


class NewsDiscussionComment(Comment):
	def validate(self):
		super().validate()
		if self.reference_doctype != news.ARTICLE or self.comment_type != "Comment":
			return
		user = frappe.session.user
		if not _can_read_article(self.reference_name, user):
			raise frappe.PermissionError
		if parent := self.get("custom_reply_to"):
			visibility = _CommentVisibility(news.ARTICLE, self.reference_name, user, [])
			if not visibility.allows(parent):
				frappe.throw(
					_("You can only reply to a visible comment on this article."), frappe.PermissionError
				)
		if self.meta.has_field("custom_visibility"):
			visibility = self.get("custom_visibility") or "Visible to everyone"
			if visibility not in {"Visible to everyone", "Visible to mentioned", "Visible to only you"}:
				frappe.throw(_("Select a valid comment visibility."))
			self.custom_visibility = visibility
			self.set(
				"custom_mentions",
				[
					{"user": recipient}
					for recipient in sorted(set(extract_mentions(self.content or "")))
					if _can_read_article(self.reference_name, recipient)
				],
			)

	def after_insert(self):
		if self.reference_doctype != news.ARTICLE:
			return super().after_insert()
		if self.comment_type != "Comment":
			return
		from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

		recipients = []
		for recipient in set(extract_mentions(self.content or "")):
			if not _can_read_article(self.reference_name, recipient):
				continue
			visibility = _CommentVisibility(news.ARTICLE, self.reference_name, recipient, [])
			if visibility.allows(self.name) and frappe.db.get_value("User", recipient, "allowed_in_mentions"):
				recipients.append(recipient)
		if recipients:
			enqueue_create_notification(
				recipients,
				{
					"type": "Mention",
					"document_type": news.ARTICLE,
					"document_name": self.reference_name,
					"source_doctype": "Comment",
					"source_name": self.name,
					"from_user": self.owner,
					"subject": _("You were mentioned in a news discussion."),
					"email_content": self.content,
				},
			)
		self.notify_change("add")

	def notify_change(self, action):
		if self.reference_doctype != news.ARTICLE:
			return super().notify_change(action)
		if self.comment_type == "Comment":
			frappe.publish_realtime(
				"dinext_news_discussion_changed",
				{},
				doctype=news.ARTICLE,
				docname=self.reference_name,
				after_commit=True,
			)


def validate_mention_delivery(doc, method=None):
	if doc.document_type != news.ARTICLE or doc.type != "Mention":
		return
	user = doc.for_user
	if not _can_read_article(doc.document_name, user):
		raise frappe.PermissionError
	names = (
		[doc.source_name]
		if doc.get("source_doctype") == "Comment"
		else frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": news.ARTICLE,
				"reference_name": doc.document_name,
				"comment_type": "Comment",
				"content": doc.get("email_content"),
			},
			pluck="name",
		)
	)
	visibility = _CommentVisibility(news.ARTICLE, doc.document_name, user, [])
	if not names or not all(name and visibility.allows(name) for name in names):
		raise frappe.PermissionError
