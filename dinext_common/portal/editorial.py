"""Dashboard data for readers and the editorial desk."""

import json
from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.permissions import SYSTEM_USER_ROLE
from frappe.utils import cint, get_datetime, now_datetime
from frappe.utils.caching import request_cache

from dinext_common.dinext_dashboard.providers.access import HubAccess
from dinext_common.portal import news, news_cover, news_ratings, publication_catalog
from dinext_common.portal import news_reports as reports
from dinext_common.portal.access import selection
from dinext_common.portal.cabinets.registry import field, link_multiselect, select, tile

WORKSPACE = "News and Articles"
MARKER = "dinext_editorial_workspace"
ASSET = "dinext-editorial.bundle.js"
NEWS_ASSET = "dinext-published-articles.bundle.js"
NEWS_LAYOUTS = (
	("list", "List"),
	("cards", "Equal Cards"),
	("masonry", "Masonry"),
	("bento", "Bento Grid"),
	("editorial", "Editorial Grid"),
)
CARD_SIZES = ("S", "M", "L")
NEWS_PAGE_SIZE = 10
QUEUES = (
	"Drafts",
	"For Revision",
	"Awaiting My Decision",
	"Scheduled",
	"Expiring Soon",
	"Published",
	"Urgent",
)
EDITORS = (news.AUTHOR, SYSTEM_USER_ROLE)
WORKSPACE_ROLES = (*EDITORS, "System Manager")
GROUPS = ("Publications", "Approvals", "Analytics", "Settings")


def provision():
	"""Reserve the stock dashboard only when no site workspace already owns the title."""
	if frappe.db.get_default(MARKER):
		_upgrade_workspace_roles()
		return
	for name in {WORKSPACE, _(WORKSPACE, lang="ru")}:
		if frappe.db.exists("Workspace", name) or frappe.db.exists("Workspace", {"title": name}):
			return
	from dinext_common.dinext_dashboard.registry import provision as install_workspaces

	frappe.db.set_default(MARKER, 1)
	install_workspaces()


def _upgrade_workspace_roles():
	if not frappe.db.exists("Workspace", WORKSPACE):
		return
	page = frappe.get_doc("Workspace", WORKSPACE)
	if {row.role for row in page.roles} != {news.AUTHOR, news.CATEGORY_OWNER, "System Manager"}:
		return
	for row in page.roles:
		if row.role == news.CATEGORY_OWNER:
			row.db_set("role", SYSTEM_USER_ROLE)
	frappe.clear_cache(doctype="Workspace")


def _may_open_editorial(user=None):
	return bool({"Administrator", "System Manager", news.AUTHOR}.intersection(frappe.get_roles(user))) or (
		news.owns_category(user)
	)


def _is_editorial_page(name):
	return (
		name == WORKSPACE
		and cint(frappe.db.get_default(MARKER))
		and frappe.get_cached_value("Workspace", name, "module") == "Dinext Portal"
	)


def workspace_permission(doc, ptype=None, user=None, **kwargs):
	if ptype in ("read", "select") and _is_editorial_page(doc.name) and not _may_open_editorial(user):
		return False


@frappe.whitelist()
def get_workspace_sidebar_items():
	from dinext_common.setup.workspace import get_workspace_sidebar_items as original

	payload = original()
	if not _may_open_editorial():
		payload["pages"] = [
			page for page in payload.get("pages", []) if not _is_editorial_page(page.get("name"))
		]
	return payload


@frappe.whitelist()
def get_desktop_page(page):
	from dinext_common.infosec.workspace import get_desktop_page as original

	target = frappe.parse_json(page)
	if isinstance(target, dict) and _is_editorial_page(target.get("name")) and not _may_open_editorial():
		raise frappe.PermissionError
	return original(page)


def provider():
	editor_roles = EDITORS if news.owns_category() else (news.AUTHOR,)

	def widget(label, loader, *fields, roles=editor_roles, asset=ASSET):
		return {
			"label": _(label),
			"asset": asset,
			"roles": roles,
			"load": f"dinext_common.portal.editorial.{loader}",
			"fields": [df for df in fields if df],
		}

	def choices(key, title, values):
		return select(key, title, [(v, v) for v in values])

	limit = field("items", "Number of Records", "Int")
	types = {
		"news_published": widget(
			"Published Articles",
			"published_articles",
			link_multiselect("categories", "News Categories", news.ARTICLE, "topic", legacy_option="category"),
			link_multiselect("publication_kinds", "Publication Kinds", news.ARTICLE, "publication_kind"),
			limit | {"description": _("Leave blank to load publications as you scroll.")},
			field("show_all", "Show All News Link", "Check"),
			field("show_image", "Show Cover Image", "Check", default=0),
			field("show_subtitle", "Show Subtitle", "Check", default=0),
			field("show_ratings", "Show Ratings", "Check", default=0),
			select("display_mode", "Publication Layout", NEWS_LAYOUTS) | {"default": "list"},
			choices("card_size", "Card Size", CARD_SIZES)
			| {"default": "M", "depends_on": "eval:doc.provider_display_mode != 'list'"},
			roles=[],
			asset=NEWS_ASSET,
		),
		"news_counter": widget("Publication Count", "counter", choices("queue", "Editorial Queue", QUEUES)),
		"news_queue": widget(
			"Editorial Queue",
			"queue",
			choices("queue", "Editorial Queue", ("Needs Attention", "Upcoming", *QUEUES)),
			limit,
		),
		"news_trend": widget(
			"Publication Trend",
			"trend",
			choices("group_by", "Group By", ("Day", "Week", "Month", "News Category", "Publication Kind")),
			field("days", "Days", "Int"),
		),
		"news_activity": widget("Reader Activity", "activity", field("days", "Days", "Int")),
		"news_links": widget(
			"Editorial Links",
			"links",
			choices("group", "Group", (*GROUPS, "My Publications")),
			roles=[*editor_roles, "System Manager"],
		),
	}
	pages = {}
	if frappe.db.get_default(MARKER):
		pages[WORKSPACE] = {
			"workspace": {
				"module": "Dinext Portal",
				"icon": "file",
				"roles": [{"role": role} for role in WORKSPACE_ROLES],
			},
			"widgets": defaults(),
		}
	return {"types": types, "pages": pages}


def defaults():
	def shortcut(key, title, x, dt, view="List"):
		return tile(key, "shortcut", x, 0, 3, 2, title=title, target_type="DocType", target=dt, view=view)

	rows = [
		shortcut("news-new", "Create Publication", 0, news.ARTICLE, "New"),
		tile(
			"news-own",
			"news_links",
			3,
			0,
			3,
			2,
			title="My Publications",
			options=json.dumps({"group": "My Publications"}),
		),
		shortcut("news-calendar", "Publication Calendar", 6, news.ARTICLE, "Calendar"),
		shortcut("news-topics", "News Categories", 9, news.CATEGORY),
	]
	for label, x, width, accent in zip(
		QUEUES[:5], (0, 2, 4, 7, 9), (2, 2, 3, 2, 3), ("gray", "orange", "blue", "green", "red"), strict=True
	):
		rows.append(
			tile(
				"news-count-" + frappe.scrub(label),
				"news_counter",
				x,
				2,
				width,
				3,
				title=label,
				border="accent",
				accent=accent,
				options=json.dumps({"queue": label}),
			)
		)
	for idx, label in enumerate(("Needs Attention", "Upcoming")):
		rows.append(
			tile(
				"news-" + frappe.scrub(label),
				"news_queue",
				idx * 6,
				5,
				6,
				7,
				title=label,
				border="line",
				options=json.dumps({"queue": label, "items": 3}),
			)
		)
	rows += [
		tile("news-trend", "news_trend", 0, 12, 6, 8, title="Publication Trend", border="line"),
		tile("news-activity", "news_activity", 6, 12, 6, 8, title="Reader Activity", border="line"),
	]
	for idx, group in enumerate(GROUPS):
		rows.append(
			tile(
				"news-links-" + group.lower(),
				"news_links",
				idx * 3,
				20,
				3,
				8,
				title=group,
				border="line",
				options=json.dumps({"group": group}),
			)
		)
	return rows


def published_articles(workspace, options):
	"""The reader widget always uses the public window, including in editor previews."""
	scope = _publication_scope(**{
		key: options.get(key) for key in (
			"category", "categories", "publication_kinds", "show_image", "show_subtitle", "show_ratings",
		)
	})
	if scope is None:
		return
	limit = cint(options.get("items"))
	limit = min(max(limit, 1), 50) if limit else 0
	mode = options.get("display_mode")
	size = options.get("card_size")
	page = _publication_page(limit=limit, **scope)
	return {
		"items": page["items"],
		"pagination": scope | {"cursor": page["next_cursor"]} if page["next_cursor"] else None,
		"can_create": bool(frappe.has_permission(news.ARTICLE, "create")),
		"show_all": bool(cint(options.get("show_all"))),
		"display_mode": mode if mode in tuple(key for key, _label in NEWS_LAYOUTS) else "list",
		"card_size": size if size in CARD_SIZES else "M",
	}


def _publication_scope(category, categories, publication_kinds, show_image, show_subtitle, show_ratings):
	if not frappe.has_permission(news.ARTICLE, "read"):
		return None
	if categories is None and category is not None:
		if not isinstance(category, str) or (
			category and not frappe.db.exists(news.CATEGORY, {"name": category, "disabled": 0})
		):
			return None
		categories = [category] if category else []
	try:
		categories = selection(frappe.parse_json(categories))
		publication_kinds = selection(frappe.parse_json(publication_kinds))
	except ValueError:
		return None
	if categories is None or publication_kinds is None:
		return None
	return {
		"categories": categories,
		"publication_kinds": publication_kinds,
		"show_image": int(bool(cint(show_image))),
		"show_subtitle": int(bool(cint(show_subtitle))),
		"show_ratings": int(bool(cint(show_ratings))),
	}


def _publication_cursor(cursor):
	try:
		pinned, published_on, name = frappe.parse_json(cursor)
		stamp = datetime.fromisoformat(published_on)
		if (
			type(pinned) is int
			and pinned in (0, 1)
			and stamp.tzinfo is None
			and isinstance(name, str)
			and 0 < len(name) <= 140
		):
			return pinned, stamp, name
	except (TypeError, ValueError):
		pass
	frappe.throw(_("Invalid publication cursor."))


@frappe.whitelist(methods=["GET"])
def get_published_articles_page(
	cursor, category: str | None = None, show_image=0, show_subtitle=0, show_ratings=0,
	categories=None, publication_kinds=None,
):
	scope = _publication_scope(category, categories, publication_kinds, show_image, show_subtitle, show_ratings)
	if scope is None:
		raise frappe.PermissionError
	return _publication_page(**scope, cursor=_publication_cursor(cursor))


def _publication_ranges(cursor):
	if not cursor:
		yield []
		return
	pinned, stamp, name = cursor
	yield [["pinned", "=", pinned], ["published_on", "=", stamp], ["name", "<", name]]
	yield [["pinned", "=", pinned], ["published_on", "<", stamp]]
	if pinned:
		yield [["pinned", "=", 0]]


def _publication_page(categories, publication_kinds, show_image, show_subtitle, show_ratings, *, limit=0, cursor=None):
	fields = [
		"name",
		"headline",
		"topic",
		"priority",
		"pinned",
		"published_on",
		"publish_until",
		"docstatus",
		"background_color",
	]
	if show_subtitle:
		fields.append("subtitle")
	if show_image:
		fields.append("cover_image")
	now = news.now_datetime()
	filters = [["docstatus", "=", 1], ["published_on", "<=", now]]
	for values, column, doctype in (
		(categories, "topic", news.CATEGORY),
		(publication_kinds, "publication_kind", publication_catalog.KIND),
	):
		if not values:
			continue
		# Restrict the publication query to active names already selected by the editor.
		active = frappe.get_all(doctype, filters={"name": ["in", values], "disabled": 0}, pluck="name")
		if not active:
			return {"items": [], "next_cursor": None}
		filters.append([column, "in", active])
	page_size = limit or NEWS_PAGE_SIZE
	fetch_size = page_size if limit else page_size + 1
	items = []
	for bounds in _publication_ranges(cursor):
		if len(items) == fetch_size:
			break
		for row in _publication_rows(fields, filters + bounds, now, fetch_size):
			items.append(row)
			if len(items) == fetch_size:
				break
	next_cursor = None
	if len(items) > page_size:
		items.pop()
		last = items[-1]
		next_cursor = [last.pinned, str(last.published_on), last.name]
	publication_catalog.set_labels(items, "topic", news.CATEGORY)
	if show_image:
		urls = news_cover.urls_for(items)
		for item in items:
			item.pop("cover_image", None)
			if url := urls.get(item.name):
				item.cover_url = url
	if show_ratings:
		summaries = news_ratings.rating_summaries([item.name for item in items])
		for item in items:
			if item.name in summaries:
				item.ratings = summaries[item.name]
	return {"items": items, "next_cursor": next_cursor}


def _publication_rows(fields, filters, now, batch_size):
	start = 0
	while True:
		rows = frappe.get_list(
			news.ARTICLE,
			fields=fields,
			filters=filters,
			or_filters=[["publish_until", "is", "not set"], ["publish_until", ">", now]],
			order_by="pinned desc, published_on desc, name desc",
			start=start,
			page_length=batch_size,
		)
		for row in rows:
			if news.is_published(row, now) and news._can_read_article(
				frappe.get_doc(news.ARTICLE, row.name), frappe.session.user
			):
				yield row
		if len(rows) < batch_size:
			break
		start += len(rows)


@request_cache
def _desk_rows(user):
	# All instances on the same dashboard share one permission-checked query.
	return reports.editorial_rows()


def _selection(options, default):
	selected = options.get("queue") or default
	if selected not in (*QUEUES, "Needs Attention", "Upcoming"):
		raise frappe.ValidationError
	return selected, [row for row in _desk_rows(frappe.session.user) if selected in row.queues]


def counter(workspace, options):
	selected, rows = _selection(options, "Drafts")
	return {"queue": selected, "count": len(rows)}


def queue(workspace, options):
	selected, rows = _selection(options, "Needs Attention")

	def deadline(row):
		return row.publish_until if "Expiring Soon" in row.queues else row.published_on

	rows.sort(key=lambda row: get_datetime(deadline(row)))
	return {
		"queue": selected,
		"items": [
			dict(
				name=r.name,
				headline=r.headline,
				status=r.status,
				topic=r.topic,
				topic_label=r.topic_label,
				owner=r.owner,
				date=deadline(r),
				ending="Expiring Soon" in r.queues,
			)
			for r in rows[: min(max(cint(options.get("items")) or 5, 1), 50)]
		],
	}


def _window(options):
	end = now_datetime()
	days = min(max(cint(options.get("days")) or 30, 1), 3660)
	start = get_datetime(end.date()) - timedelta(days=days - 1)
	return start, end, {"from_date": str(start.date()), "to_date": str(end.date())}


def trend(workspace, options):
	start, end, filters = _window(options)
	group = options.get("group_by") or "Week"
	if group not in ("Day", "Week", "Month", "News Category", "Publication Kind"):
		return
	counts = reports.release_counts(_desk_rows(frappe.session.user), start, end, group)
	return {
		"labels": [label for label, _value in counts],
		"values": [value for _label, value in counts],
		"filters": {**filters, "group_by": group},
	}


def activity(workspace, options):
	_start, _end, filters = _window(options)
	_columns, rows, message = reports.analytics(filters)
	metrics = ["comments", "ratings"]
	if reports.recording_since():
		metrics.insert(0, "openings")
	return {
		"summary": [{"label": _(key.title()), "count": sum(r[key] or 0 for r in rows)} for key in metrics],
		"filters": filters,
		"message": message,
	}


def links(workspace, options):
	group = options.get("group") or "Publications"
	access = HubAccess()
	items = []

	def report(name, title=None, **filters):
		if access.card_route("Report", name):
			items.append(dict(label=_(title or name), route=["query-report", name], filters=filters))

	def document(dt, **filters):
		if access.card_route("DocType", dt):
			single = frappe.get_meta(dt).issingle
			items.append(
				dict(label=_(dt), route=["Form", dt, dt] if single else ["List", dt, "List"], filters=filters)
			)

	if (
		group == "My Publications"
		and news.AUTHOR not in frappe.get_roles()
		and frappe.session.user != "Administrator"
	):
		return
	if group == "My Publications":
		report(reports.PLAN, "My Publications", mine=1)
	elif group == "Publications":
		report(reports.PLAN)
		for key in ("Drafts", "In Review", "Scheduled", "Published", "Archived"):
			report(reports.PLAN, key, queue=key)
	elif group == "Approvals":
		for name in (
			"My Approvals",
			"My Approval History",
			"Approval Duration",
			"Approval Deadline Discipline",
		):
			report(name, reference_doctype=news.ARTICLE)
	elif group == "Analytics":
		report(reports.ANALYTICS)
		report(
			reports.ANALYTICS,
			"Popular Articles",
			rank_by="Openings" if reports.recording_since() else "Comments",
		)
		report(reports.PLAN, "Publication Trend", group_by="Month")
		report(reports.GAPS)
	elif group == "Settings":
		for dt in (news.CATEGORY, "Publication Kind", reports.SETTINGS, "Desk Announcement Settings"):
			document(dt)
		for dt in ("Workflow", "Desk Announcement Delivery"):
			document(dt, document_type=news.ARTICLE)
	return {"items": items, "single": group == "My Publications"} if items else None
