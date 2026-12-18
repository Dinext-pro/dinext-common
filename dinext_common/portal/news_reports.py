"""Live editorial reports. Never use reader access as an editorial grant."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import timedelta

import frappe
from frappe import _
from frappe.desk.query_report import get_report_doc
from frappe.utils import cint, get_datetime, getdate, now_datetime

from dinext_common.document_follow import _CommentVisibility
from dinext_common.portal import news, publication_catalog

PLAN = "Editorial Plan"
ANALYTICS = "Publication Analytics"
GAPS = "Categories Without Publications"
REPORTS = (PLAN, ANALYTICS, GAPS)
SETTINGS = "Publication Settings"
LOG_PREFIX = "news-visit-"
FILTER_FIELDS = {
	"publication": "name",
	"topic": "topic",
	"company": "company",
	"publication_kind": "publication_kind",
	"author": "owner",
}


def authorized(report):
	user = frappe.session.user
	roles = set(frappe.get_roles())
	return user == "Administrator" or (
		(news.owns_category(user) or (report != GAPS and news.AUTHOR in roles))
		and frappe.has_permission(news.ARTICLE, "read")
		and frappe.has_permission(news.ARTICLE, "report")
	)


def check(report):
	if not authorized(report):
		raise frappe.PermissionError
	get_report_doc(report)


def report_access(target, check):
	if target.kind == "Report" and target.name in REPORTS:
		if not authorized(target.name):
			return False
		if check == "report_metadata":
			return valid_report(frappe.get_cached_doc("Report", target.name))


def valid_report(report):
	return (
		report.name in REPORTS
		and report.ref_doctype == news.ARTICLE
		and report.module == "Dinext Portal"
		and report.is_standard == "Yes"
		and report.report_type == "Script Report"
	)


def report_metadata(name):
	check(name)
	report = get_report_doc(name)
	if not valid_report(report):
		raise frappe.PermissionError
	if frappe.response.docs is None:
		frappe.response.docs = []
	frappe.response.docs.append(
		{
			key: report.get(key)
			for key in (
				"doctype",
				"name",
				"is_standard",
				"ref_doctype",
				"report_name",
				"report_type",
				"filters",
			)
		}
	)


def recording_since():
	if frappe.db.get_single_value(SETTINGS, "record_openings"):
		return frappe.db.get_single_value(SETTINGS, "recording_since")


@frappe.whitelist(methods=["POST"])
def record_opening(publication: str, visit: str):
	"""One event per displayed Desk route. Retries share the same primary key."""
	if not recording_since():
		return False
	if not re.fullmatch(r"[a-fA-F0-9]{32}", visit):
		raise frappe.ValidationError
	user = frappe.session.user
	doc = news._article_for_feedback(publication)
	if not doc or not news.is_published(doc) or not news._can_read_article(doc, user):
		raise frappe.PermissionError
	key = hashlib.sha256(json.dumps([publication, user, visit]).encode()).hexdigest()
	frappe.get_doc(
		{
			"doctype": "View Log",
			"viewed_by": user,
			"reference_doctype": news.ARTICLE,
			"reference_name": publication,
		}
	).insert(set_name=LOG_PREFIX + key, ignore_permissions=True, ignore_if_duplicate=True)
	return True


def period(filters):
	today = getdate()
	start = getdate(filters.get("from_date") or today - timedelta(days=29))
	last = getdate(filters.get("to_date") or today)
	if last < start:
		frappe.throw(_("The end date must not precede the start date."))
	return get_datetime(start), get_datetime(last + timedelta(days=1))


def column(key, label, type_="Data", width=145, **options):
	return dict(fieldname=key, label=_(label), fieldtype=type_, width=width, **options)


def article_columns():
	return [
		column("publication", "Publication", "Link", 155, options=news.ARTICLE),
		column("headline", "Headline", width=290),
		column("topic_label", "News Category", width=180),
		column("publication_kind_label", "Publication Kind"),
		column("owner", "Author", width=190),
	]


def managed(filters, *, conditions=None):
	"""Intersect native list permissions with current authorship or category ownership."""
	user = frappe.session.user
	roles = frappe.get_roles()
	clauses = list(conditions or [])
	for key, field in FILTER_FIELDS.items():
		value = filters.get(key)
		if value:
			if not isinstance(value, str):
				raise frappe.ValidationError
			clauses.append([field, "=", value])
	alternatives = []
	if user != "Administrator":
		if news.AUTHOR in roles:
			alternatives.append(["owner", "=", user])
		if news.owns_category(user):
			topics = frappe.get_list(
				news.CATEGORY, filters={"category_owner": user}, pluck="name", limit_page_length=0
			)
			if topics:
				alternatives.append(["topic", "in", topics])
		if not alternatives:
			return []
	rows = frappe.get_list(
		news.ARTICLE,
		filters=clauses,
		or_filters=alternatives,
		fields=[
			"name",
			"headline",
			"topic",
			"publication_kind",
			"company",
			"owner",
			"category_owner",
			"docstatus",
			"workflow_state",
			"priority",
			"published_on",
			"publish_until",
			"urgent_until",
		],
		limit_page_length=0,
		order_by="published_on desc, name desc",
	)
	current_owners = (
		dict(
			frappe.get_all(
				news.CATEGORY,
				filters={"name": ["in", list({r.topic for r in rows})]},
				fields=["name", "category_owner"],
				as_list=True,
			)
		)
		if rows
		else {}
	)
	result = []
	for row in rows:
		row.publication = row.name
		row.category_owner = current_owners.get(row.topic)
		if news.manages_article(row, user) and news._can_read_article(
			frappe.get_doc(dict(row, doctype=news.ARTICLE)), user
		):
			result.append(row)
	publication_catalog.set_labels(result, "topic", news.CATEGORY)
	publication_catalog.set_labels(result, "publication_kind", publication_catalog.KIND)
	return result


def _metrics(names, start, end):
	"""Scope privileged log reads to the already authorized article IDs and site dates."""
	since = recording_since()
	collect = bool(since and get_datetime(since) < end)
	data = {
		name: frappe._dict(
			openings=0 if collect else None,
			readers=0 if collect else None,
			comments=0,
			ratings=0,
			average=None,
		)
		for name in names
	}
	if not names:
		return data
	window = [["creation", ">=", start], ["creation", "<", end]]
	ref = [["reference_doctype", "=", news.ARTICLE], ["reference_name", "in", names]]
	if collect:
		views = frappe.get_all(
			"View Log",
			filters=ref + window + [["name", "like", LOG_PREFIX + "%"], ["creation", ">=", since]],
			fields=["reference_name", "count(*) as openings", "count(distinct viewed_by) as readers"],
			group_by="reference_name",
		)
		for row in views:
			data[row.reference_name].update(openings=row.openings, readers=row.readers)
	threads = defaultdict(list)
	meta = frappe.get_meta("Comment")
	fields = ["name", "reference_doctype", "reference_name", "owner"]
	fields.extend(key for key in ("custom_visibility", "custom_reply_to") if meta.has_field(key))
	for item in frappe.get_all(
		"Comment", filters=ref + window + [["comment_type", "=", "Comment"]], fields=fields
	):
		threads[item.reference_name].append(item)
	for name, comments in threads.items():
		visibility = _CommentVisibility(news.ARTICLE, name, frappe.session.user, comments)
		data[name].comments = sum(visibility.allows(row.name) for row in comments)
	if frappe.has_permission(news.RATING, "read"):
		scores = defaultdict(dict)
		for item in frappe.get_list(
			news.RATING,
			filters=[*window, ["publication", "in", names]],
			fields=["publication", "owner", "score"],
			limit_page_length=0,
		):
			scores[item.publication][item.owner] = item.score
		for name, values in scores.items():
			data[name].ratings = len(values)
			data[name].average = round(5 * sum(values.values()) / len(values), 2)
	return data


def analytics(filters=None):
	check(ANALYTICS)
	filters = filters or {}
	start, end = period(filters)
	rows = managed(filters, conditions=[["docstatus", "in", [1, 2]], ["published_on", "<", end]])
	cutoff = min(end, now_datetime())
	rows = [
		row
		for row, begin, finish, _known in publication_intervals(rows)
		if begin < cutoff and (finish is None or finish > max(begin, start))
	]
	metrics = _metrics([r.name for r in rows], start, end)
	for row in rows:
		row.update(metrics[row.name])
	sort = {
		"Openings": "openings",
		"Unique Readers": "readers",
		"Comments": "comments",
		"Ratings": "ratings",
		"Average Rating (1-5)": "average",
	}.get(filters.get("rank_by"))
	if sort in ("openings", "readers", "comments", "ratings", "average"):
		rows.sort(key=lambda r: r[sort] if r[sort] is not None else -1, reverse=True)
	columns = [
		*article_columns(),
		column("openings", "Openings", "Int"),
		column("readers", "Unique Readers", "Int"),
		column("comments", "Comments", "Int"),
		column("ratings", "Ratings", "Int"),
		column("average", "Average Rating (1-5)", "Float", 165, precision=2),
	]
	since = recording_since()
	message = None
	if not since or get_datetime(since) >= end:
		message = _("Opening data is unavailable for this period.")
	elif get_datetime(since) > start:
		message = _("Opening data is available only since {0}.").format(
			frappe.format_value(since, "Datetime")
		)
	return columns, rows, message


def publication_intervals(rows):
	"""Reconstruct a submitted document's actual window without fabricating historical events."""
	history = defaultdict(dict)
	if rows:
		for version in frappe.get_all(
			"Version",
			filters={"ref_doctype": news.ARTICLE, "docname": ["in", [row.name for row in rows]]},
			fields=["docname", "data", "creation"],
			order_by="creation asc",
		):
			for change in (frappe.parse_json(version.data) or {}).get("changed", []):
				if change[0] == "docstatus":
					history[version.docname][cint(change[2])] = get_datetime(version.creation)
	for row in rows:
		times = history[row.name]
		start = get_datetime(row.published_on)
		end = get_datetime(row.publish_until) if row.publish_until else None
		if 1 in times:
			start = max(start, times[1])
		if 2 in times:
			end = min(end, times[2]) if end else times[2]
		known = 1 in times and (row.docstatus == 1 or 2 in times)
		yield row, start, end, known


def coverage(filters=None):
	check(GAPS)
	filters = filters or {}
	start, end = period(filters)
	end = min(end, now_datetime())
	if start >= end:
		frappe.throw(_("Select a period that has already started."))
	where = {"disabled": 0}
	if frappe.session.user != "Administrator":
		where["category_owner"] = frappe.session.user
	if filters.get("topic"):
		if not isinstance(filters["topic"], str):
			raise frappe.ValidationError
		where["name"] = filters["topic"]
	topics = frappe.get_list(
		news.CATEGORY, filters=where, fields=["name", "category_title", "category_owner"], limit_page_length=0
	)
	rows = managed(
		{"topic": filters.get("topic")}, conditions=[["docstatus", "in", [1, 2]], ["published_on", "<", end]]
	)
	covered, unknown, last = set(), set(), {}
	for row, begin, finish, known in publication_intervals(rows):
		if begin >= end or (finish and finish <= begin):
			continue
		if finish and finish <= start:
			if known:
				last[row.topic] = max(last.get(row.topic, begin), begin)
		elif known:
			covered.add(row.topic)
		else:
			unknown.add(row.topic)
	result = []
	for topic in topics:
		if topic.name in covered:
			continue
		incomplete = topic.name in unknown
		result.append(
			dict(
				topic=topic.name,
				topic_label=publication_catalog.translate_title(news.CATEGORY, topic.category_title),
				category_owner=where.get("category_owner", topic.category_owner),
				last_release=last.get(topic.name),
				days=None
				if incomplete
				else (end - timedelta(microseconds=1)).date().toordinal() - start.date().toordinal() + 1,
				status=_("Insufficient history") if incomplete else _("No publications"),
			)
		)
	return [
		column("topic", "News Category", "Link", 225, options=news.CATEGORY),
		column("category_owner", "Category Owner", width=200),
		column("last_release", "Last Publication", "Datetime", 180),
		column("days", "Days Without Content", "Int", 175),
		column("status", "Status", width=190),
	], result


def editorial_rows(filters=None):
	from dinext_common.workflow_approval.api import get_personal_queue
	from dinext_common.workflow_approval.scenarios import service

	check(PLAN)
	filters = dict(filters or {})
	if cint(filters.get("mine")):
		filters["author"] = frappe.session.user
	rows = managed(filters)
	draft_names = [row.name for row in rows if row.docstatus == 0]
	# Read full workflow context only for drafts inside the already checked editorial scope.
	drafts = (
		{
			row.name: frappe.get_doc(dict(row, doctype=news.ARTICLE))
			for row in frappe.get_all(news.ARTICLE, filters={"name": ["in", draft_names]}, fields=["*"])
		}
		if draft_names
		else {}
	)
	contexts = service.read_contexts(news.ARTICLE, drafts)[1] if drafts else {}
	pending = (
		{r.reference_name for r in get_personal_queue({"reference_doctype": news.ARTICLE})}
		if drafts
		else set()
	)
	settings = frappe.get_cached_doc(SETTINGS)
	now = now_datetime()
	horizon = now + timedelta(days=cint(settings.warning_days))
	for row in rows:
		queues = []
		if row.docstatus == 0:
			state = contexts[row.name]["context"]["state"] or row.workflow_state
			if state and state == settings.revision_state:
				status = "For Revision"
				queues.append("Needs Attention")
			elif state and state == settings.draft_state:
				status = "Drafts"
			elif state and state == settings.review_state:
				status = "In Review"
			else:
				status = state or "Drafts"
			# Author-side request transitions also have a workflow task. They are not review decisions.
			if row.name in pending and status not in ("Drafts", "For Revision"):
				queues.extend(("Awaiting My Decision", "Needs Attention"))
		elif row.docstatus == 2:
			status = "Withdrawn"
			queues.append("Archived")
		elif get_datetime(row.published_on) > now:
			status = "Scheduled"
			queues.append("Upcoming")
		elif news.is_published(row, now):
			status = "Published"
			if row.publish_until and get_datetime(row.publish_until) <= horizon:
				queues.extend(("Expiring Soon", "Needs Attention", "Upcoming"))
			if row.priority == "Urgent" and (not row.urgent_until or get_datetime(row.urgent_until) > now):
				queues.append("Urgent")
		else:
			status = "Expired"
			queues.append("Archived")
		row.status = _(status)
		row.queues = [status, *queues]
	return rows


def release_counts(rows, start, end, group):
	counts = Counter()
	labels = {}
	for row, release, finish, known in publication_intervals([r for r in rows if r.docstatus in (1, 2)]):
		if not known or not start <= release < end or (finish and finish <= release):
			continue
		if group == "Publication Kind":
			key = row.publication_kind or ""
			labels[key] = row.publication_kind_label or _("Unspecified")
		elif group == "News Category":
			key = row.topic
			labels[key] = row.topic_label
		else:
			key = release.strftime({"Week": "%G-W%V", "Month": "%Y-%m"}.get(group, "%Y-%m-%d"))
			labels[key] = key
		counts[key] += 1
	return [(labels[key], value) for key, value in sorted(counts.items())]


def plan(filters=None):
	filters = filters or {}
	rows = editorial_rows(filters)
	if filters.get("queue"):
		rows = [r for r in rows if filters["queue"] in r.queues]
	group = filters.get("group_by")
	if group:
		start, end = period(filters)
		counts = release_counts(rows, start, min(now_datetime(), end), group)
		return (
			[column("period", "Group", width=240), column("count", "Publications", "Int")],
			[{"period": label, "count": value} for label, value in counts],
			None,
			{
				"type": "bar",
				"data": {
					"labels": [label for label, _value in counts],
					"datasets": [{"name": _("Publications"), "values": [value for _label, value in counts]}],
				},
			},
		)
	if filters.get("from_date"):
		rows = [r for r in rows if getdate(r.published_on) >= getdate(filters["from_date"])]
	if filters.get("to_date"):
		rows = [r for r in rows if getdate(r.published_on) <= getdate(filters["to_date"])]
	return [
		*article_columns(),
		column("category_owner", "Category Owner", width=200),
		column("status", "Status"),
		column("published_on", "Publish From", "Datetime", 175),
		column("publish_until", "Publish Until", "Datetime", 175),
		column("company", "Company", width=200),
	], rows


@frappe.whitelist()
def calendar_events(start: str, end: str, filters=None):
	from dinext_common.dinext_dashboard.providers.widgets import filters as validated_filters

	check(PLAN)
	conditions = []
	for key, operator, value in validated_filters(
		frappe.as_json(frappe.parse_json(filters) or []), news.ARTICLE
	):
		if key not in {
			*FILTER_FIELDS.values(),
			"docstatus",
			"workflow_state",
			"priority",
			"published_on",
			"publish_until",
		}:
			raise frappe.ValidationError
		conditions.append([key, operator, value])
	begin, finish = get_datetime(start), get_datetime(end)
	rows = managed({}, conditions=[*conditions, ["docstatus", "!=", 2], ["published_on", "<", finish]])
	return [
		dict(
			name=r.name,
			headline=r.headline,
			published_on=r.published_on,
			publish_until=r.publish_until,
			docstatus=r.docstatus,
		)
		for r in rows
		if (
			get_datetime(r.publish_until) > begin
			if r.publish_until
			else get_datetime(r.published_on) >= begin
		)
	]
