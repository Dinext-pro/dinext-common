"""Keep a news cover on the native File route with the article's access rules."""

from io import BytesIO
from mimetypes import guess_type
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils import cint
from PIL import Image

from dinext_common.portal import news
from dinext_common.portal.news_setup import PENDING

FIELD = "cover_image"
TEMPORARY = "new-corporate-news-"
COVER = {"attached_to_doctype": news.ARTICLE, "attached_to_field": FIELD}


def _is_cover(file):
	return file and file.attached_to_doctype == news.ARTICLE and file.attached_to_field == FIELD


def _can_edit(file, article, user):
	if article:
		return (
			article.docstatus == 0
			and article.workflow_state != PENDING
			and article.has_permission("write", user=user)
		)
	return (
		(file.attached_to_name or "").startswith(TEMPORARY)
		and file.owner == user
		and frappe.has_permission(news.ARTICLE, "write", user=user)
	)


def file_permission(doc, ptype=None, user=None, **kwargs):
	if not _is_cover(doc):
		return
	user = user or frappe.session.user
	article = None
	if doc.attached_to_name and not doc.attached_to_name.startswith(TEMPORARY):
		article = news._article_for_feedback(doc.attached_to_name)
	if ptype == "share":
		return False
	if ptype in {"create", "write", "delete"} or not article:
		return None if _can_edit(doc, article, user) else False
	return None if news._can_read_article(article, user) else False


def file_query(user=None, doctype=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return ""
	file = frappe.qb.DocType("File")
	article = frappe.qb.DocType(news.ARTICLE)
	ordinary = (
		file.attached_to_doctype.isnull()
		| (file.attached_to_doctype != news.ARTICLE)
		| file.attached_to_field.isnull()
		| (file.attached_to_field != FIELD)
	)
	if not news._restricted(user):
		accessible = (
			frappe.qb.from_(article).select(article.name).where(news._article_condition(article, user))
		)
		temporary = file.attached_to_name.like(TEMPORARY + "%") & (file.owner == news._value(user))
		ordinary |= file.attached_to_name.isin(accessible) | temporary
	# Standard query hooks concatenate their conditions with AND.
	condition = ordinary.get_sql(quote_char="`", with_namespace=True)
	return f"({condition})"


def validate_file(doc, method=None):
	before = doc.get_doc_before_save()
	if before and before.is_private and not cint(doc.is_private) and before.content_hash:
		# Frappe moves all File records for the same content when it changes privacy.
		if frappe.db.exists("File", COVER | {"content_hash": before.content_hash}):
			frappe.throw(_("A publication cover must remain a private attachment."))
	if (
		before
		and _is_cover(before)
		and (
			not _is_cover(doc)
			or before.attached_to_name != doc.attached_to_name
			or before.file_url != doc.file_url
		)
	):
		frappe.throw(_("A publication cover must remain attached to its article."))
	if not _is_cover(doc):
		return
	if file_permission(doc, "write") is False:
		raise frappe.PermissionError
	if not cint(doc.is_private) or not (doc.file_url or "").startswith("/private/files/"):
		frappe.throw(_("A publication cover must remain a private attachment."))
	try:
		with Image.open(BytesIO(doc.get_content())) as image:
			mime = Image.MIME.get(image.format)
			image.verify()
	except (OSError, TypeError, ValueError, Image.DecompressionBombError):
		mime = None
	if not mime or mime != guess_type(doc.file_url)[0]:
		frappe.throw(_("Attach a valid image as the publication cover."))


def validate_article_cover(article):
	temporary = article.get("__temporary_name") if article.is_new() else None
	filters = COVER | {
		"attached_to_name": temporary or article.name,
		"file_url": article.cover_image,
		"is_private": 1,
	}
	if temporary:
		filters["owner"] = frappe.session.user
	if not frappe.db.exists("File", filters):
		frappe.throw(_("Attach a private cover image to this article."))


def urls_for(articles):
	"""Resolve exact File links for the articles already authorized by the caller."""
	covers = {article.name: article.cover_image for article in articles if article.cover_image}
	if not covers:
		return {}
	files = frappe.get_all(
		"File",
		filters=COVER | {"attached_to_name": ["in", list(covers)], "is_private": 1},
		fields=["name", "attached_to_name", "file_url"],
		order_by="creation desc, name desc",
	)
	urls = {}
	for file in files:
		if file.file_url == covers[file.attached_to_name] and file.file_url.startswith("/private/files/"):
			urls.setdefault(
				file.attached_to_name, quote(file.file_url, safe="/") + "?" + urlencode({"fid": file.name})
			)
	return urls
