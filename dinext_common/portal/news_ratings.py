"""Permission-scoped ratings for Corporate News in Desk."""

from datetime import datetime

import frappe
from frappe import _

from dinext_common.portal import news

PAGE_SIZE = 5


def rating_summaries(publications):
	if not publications or not frappe.has_permission(news.RATING, "read"):
		return {}
	summaries = {name: {"count": 0} for name in publications}
	for row in frappe.get_list(
		news.RATING,
		filters={"publication": ["in", publications]},
		fields=["publication", "count(name) as ratings", "avg(score) as average"],
		group_by="publication",
		order_by="publication",
		limit_page_length=0,
	):
		summaries[row.publication] = {"count": row.ratings, "average": round(float(row.average) * 5, 2)}
	return summaries


@frappe.whitelist(methods=["GET"])
def get_article_feedback(publication: str, cursor=None):
	user = frappe.session.user
	article = news._article_for_feedback(publication)
	if not article or article.docstatus != 1 or not news._can_read_article(article, user):
		raise frappe.PermissionError

	can_read = frappe.has_permission(news.RATING, "read")
	page = _review_page(publication, cursor) if can_read else {"items": [], "next_cursor": None}
	if cursor:
		return page

	current = None
	if can_read:
		ratings = frappe.get_list(
			news.RATING,
			filters={"publication": publication, "owner": user},
			fields=["name", "score", "feedback"],
			page_length=1,
		)
		current = ratings[0] if ratings else None
	may_save = False
	if news.is_published(article):
		may_save = (
			frappe.has_permission(news.RATING, "write", doc=frappe.get_doc(news.RATING, current.name))
			if current
			else frappe.has_permission(news.RATING, "create")
		)
	return page | {
		"summary": rating_summaries([publication]).get(publication) if can_read else None,
		"current": current,
		"can_rate": bool(may_save),
		"visibility": article.rating_visibility,
	}


def _review_page(publication, cursor):
	rows = []
	for bounds in _review_ranges(cursor):
		rows.extend(
			frappe.get_list(
				news.RATING,
				filters=[["publication", "=", publication], *bounds],
				fields=["name", "owner", "creation", "score", "feedback"],
				order_by="creation desc, name desc",
				page_length=PAGE_SIZE + 1 - len(rows),
			)
		)
		if len(rows) > PAGE_SIZE:
			break

	more = len(rows) > PAGE_SIZE
	rows = rows[:PAGE_SIZE]
	items = []
	for row in rows:
		profile = frappe.get_cached_value("User", row.owner, ("full_name", "user_image"), as_dict=True)
		items.append(
			{
				"name": row.name,
				"author": (profile and profile.full_name) or _("Unknown author"),
				"avatar": profile and profile.user_image,
				"creation": row.creation,
				"score": row.score,
				"feedback": row.feedback,
			}
		)
	return {
		"items": items,
		"next_cursor": [str(rows[-1].creation), rows[-1].name] if more else None,
	}


def _review_ranges(cursor):
	if not cursor:
		yield []
		return
	try:
		position = frappe.parse_json(cursor)
		if not isinstance(position, list | tuple):
			raise ValueError
		value, name = position
		stamp = datetime.fromisoformat(value)
		if stamp.tzinfo is not None or not isinstance(name, str) or not 0 < len(name) <= 140:
			raise ValueError
	except (TypeError, ValueError):
		frappe.throw(_("Invalid review position."))
	yield [["creation", "=", stamp], ["name", "<", name]]
	yield [["creation", "<", stamp]]
