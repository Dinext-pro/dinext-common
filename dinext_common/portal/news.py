"""Article and feedback policy shared by Desk, lists and delivery."""

import frappe
from frappe import _
from frappe.permissions import (
	SYSTEM_USER_ROLE,
	get_allowed_docs_for_doctype,
	get_user_permissions,
	is_system_user,
)
from frappe.utils import get_datetime, now_datetime
from pypika.terms import LiteralValue

ARTICLE = "Corporate News"
CATEGORY = "Corporate News Category"
RATING = "Publication Rating"
AUTHOR = "Corporate News Author"
CATEGORY_OWNER = "Corporate News Category Owner"
READER = "Corporate News Reader"


def category_owner(category, *, active_only=False, for_update=False):
	if not category:
		return None
	row = frappe.db.get_value(
		CATEGORY, category, ("category_owner", "disabled"), as_dict=True, for_update=for_update
	)
	if not row or (active_only and row.disabled):
		return None
	return row.category_owner


def is_published(doc, now=None):
	now = now or now_datetime()
	return bool(
		doc.docstatus == 1
		and doc.published_on
		and get_datetime(doc.published_on) <= now
		and (not doc.publish_until or now < get_datetime(doc.publish_until))
	)


def _restricted(user):
	return user in {"Guest", "System"} or not frappe.db.get_value("User", user, "enabled")


def _is_category_owner(doc, user):
	return bool(user and is_system_user(user) and category_owner(doc.topic) == user)


def _can_edit_as_category_owner(doc, user):
	if not _is_category_owner(doc, user):
		return False
	previous = doc.get_doc_before_save()
	topic = previous.topic if previous else frappe.db.get_value(ARTICLE, doc.name, "topic")
	return topic == doc.topic or category_owner(topic) == user


def owns_category(user=None):
	user = user or frappe.session.user
	return bool(
		not _restricted(user)
		and is_system_user(user)
		and frappe.db.exists(CATEGORY, {"category_owner": user})
	)


def audience_read(doctype, user):
	"""Treat the stock Desk grant as editorial plumbing and respect explicit site grants."""
	roles = set(frappe.get_roles(user))
	permissions = [
		row
		for row in frappe.get_meta(doctype).permissions
		if row.get("read")
		and not row.get("permlevel")
		and row.role in roles
		and (row.role != SYSTEM_USER_ROLE or row.doctype == "Custom DocPerm")
	]
	return any(not row.get("if_owner") for row in permissions), any(
		row.get("if_owner") for row in permissions
	)


def _can_read_as_audience(doc, user):
	read_any, read_own = audience_read(doc.doctype, user)
	return read_any or (read_own and doc.owner == user)


def is_author(doc, user):
	return doc.owner == user and AUTHOR in frappe.get_roles(user)


def resolve_approvers(doc, _transition, provider, *, for_update=False):
	if provider == AUTHOR and doc.owner and is_author(doc, doc.owner):
		return (doc.owner,)
	return ()


def filter_native_transitions(doc, transitions):
	if is_author(doc, frappe.session.user):
		return transitions
	return [
		row
		for row in transitions
		if row.get("custom_approver_source") != "Registered Source"
		or row.get("custom_approver_provider") != AUTHOR
	]


def manages_article(doc, user):
	return user == "Administrator" or is_author(doc, user) or _is_category_owner(doc, user)


def allowed_companies(permissions):
	return get_allowed_docs_for_doctype(permissions.get("Company", []), ARTICLE)


def article_permission(doc, ptype=None, user=None, **kwargs):
	user = user or frappe.session.user
	if ptype == "share":
		return False
	if user == "Administrator":
		return None
	if _restricted(user):
		return False
	companies = allowed_companies(get_user_permissions(user))
	if companies:
		# This Link uses the publication policy in place of Frappe's generic strict check.
		if doc.get("company") and doc.company not in companies:
			return False
		if ptype in {"write", "submit", "cancel", "delete"} and not doc.is_new():
			previous = doc.get_doc_before_save()
			company = (
				previous.get("company") if previous else frappe.db.get_value(ARTICLE, doc.name, "company")
			)
			if company and company not in companies:
				return False
	if ptype == "create":
		return None
	if ptype in {"submit", "cancel"}:
		return None if _can_edit_as_category_owner(doc, user) else False
	if ptype in {"write", "delete"}:
		if doc.is_new():
			return None
		if doc.docstatus == 0 and is_author(doc, user):
			return None
		if ptype == "write" and _can_edit_as_category_owner(doc, user):
			return None
		return False
	if manages_article(doc, user) or (is_published(doc) and _can_read_as_audience(doc, user)):
		return None
	return False


def _value(value):
	return LiteralValue(frappe.db.escape(str(value), percent=False))


def _publication_condition(table, now):
	stamp = _value(now)
	return (
		(table.docstatus == 1)
		& (table.published_on <= stamp)
		& (table.publish_until.isnull() | (table.publish_until > stamp))
	)


def _category_names(user):
	table = frappe.qb.DocType(CATEGORY)
	return frappe.qb.from_(table).select(table.name).where(table.category_owner == _value(user))


def _management_condition(table, user):
	condition = table.name.isnull()
	if AUTHOR in frappe.get_roles(user):
		condition |= table.owner == _value(user)
	if is_system_user(user):
		condition |= table.topic.isin(_category_names(user))
	return condition


def _article_condition(table, user):
	condition = _management_condition(table, user)
	read_any, read_own = audience_read(ARTICLE, user)
	if read_any:
		condition |= _publication_condition(table, now_datetime())
	elif read_own:
		condition |= (table.owner == _value(user)) & _publication_condition(table, now_datetime())
	# Include the linked article's organization constraints in feedback lists too.
	permissions = get_user_permissions(user)
	if companies := allowed_companies(permissions):
		condition &= (
			table.company.isnull()
			| (table.company == "")
			| table.company.isin([_value(name) for name in companies])
		)
	for field, doctype in (("topic", CATEGORY), ("name", ARTICLE)):
		allowed = get_allowed_docs_for_doctype(permissions.get(doctype, []), ARTICLE)
		if allowed:
			condition &= table[field].isin([_value(name) for name in allowed])
	return condition


def article_query(user=None, doctype=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return ""
	if _restricted(user):
		return "1=0"
	return _article_condition(frappe.qb.DocType(ARTICLE), user).get_sql(quote_char="`", with_namespace=True)


def _article_for_feedback(publication):
	try:
		return frappe.get_doc(ARTICLE, publication) if publication else None
	except frappe.DoesNotExistError:
		return None


def _can_read_article(article, user):
	return bool(
		article
		and frappe.has_permission(
			ARTICLE,
			doc=article,
			user=user,
			ignore_share_permissions=True,
		)
	)


def rating_permission(doc, ptype=None, user=None, **kwargs):
	user = user or frappe.session.user
	if ptype == "share":
		return False
	if user == "Administrator":
		return None
	if _restricted(user):
		return False
	if ptype == "create" and not doc.publication:
		return None
	article = _article_for_feedback(doc.publication)
	if not _can_read_article(article, user):
		return False
	if ptype in {"write", "create", "delete"}:
		return None if (doc.is_new() or doc.owner == user) and is_published(article) else False
	if manages_article(article, user):
		return None
	if _can_read_as_audience(doc, user) and (article.rating_visibility == "Public" or doc.owner == user):
		return None
	return False


def rating_query(user=None, doctype=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return ""
	if _restricted(user) or not frappe.has_permission(ARTICLE, user=user, ignore_share_permissions=True):
		return "1=0"
	rating = frappe.qb.DocType(RATING)
	article = frappe.qb.DocType(ARTICLE)
	access = _management_condition(article, user)
	read_any, read_own = audience_read(RATING, user)
	if read_any:
		access |= (article.rating_visibility == "Public") | (rating.owner == _value(user))
	elif read_own:
		access |= rating.owner == _value(user)
	condition = _article_condition(article, user) & access
	allowed = frappe.qb.from_(article).select(article.name).where(condition)
	return rating.publication.isin(allowed).get_sql(quote_char="`", with_namespace=True)


def validate_rating(doc):
	article = _article_for_feedback(doc.publication)
	user = frappe.session.user
	if not _can_read_article(article, user) or not is_published(article):
		frappe.throw(_("You can rate an available published article only."), frappe.PermissionError)
	if not doc.is_new():
		before = doc.get_doc_before_save()
		if before and (before.publication != doc.publication or before.owner != doc.owner):
			frappe.throw(_("The publication and evaluator of a saved rating cannot be changed."))
	else:
		doc.owner = user
		if frappe.db.exists(RATING, {"publication": doc.publication, "owner": user}):
			frappe.throw(_("You already rated this article. Open your rating to change it."))


def prevent_feedback_sharing(doc, method=None):
	if doc.share_doctype in {ARTICLE, RATING}:
		frappe.throw(_("Manage access to news and ratings through role permissions."))
