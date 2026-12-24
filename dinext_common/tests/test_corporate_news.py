from contextlib import contextmanager
from datetime import timedelta
from functools import cached_property
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe import client
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.permissions import add_permission
from frappe.tests.utils import FrappeTestCase
from frappe.utils import cint, global_search, now_datetime
from PIL import Image

from dinext_common.portal import (
	announcements,
	delivery,
	desk_search,
	native_search,
	news,
	search_settings,
	welcome_article,
)
from dinext_common.workflow_approval import api, engine
from dinext_common.workflow_approval.permissions import workflow_source_user

NEWS = "Corporate News"
CATEGORY = "Corporate News Category"
RATING = "Publication Rating"
AUTHOR = "Corporate News Author"
CATEGORY_OWNER = "Corporate News Category Owner"
READER = "Corporate News Reader"
REQUEST = "Request News Approval"
APPROVE = "Approve News"
RETURN = "Return News for Revision"
PENDING = "Pending News Approval"
REVISE = "News Revision Requested"


class TestCorporateNews(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self.previous_user = frappe.session.user
		frappe.set_user("Administrator")
		self.token = frappe.generate_hash(length=10)
		self.checkpoint = f"news_{self.token}"
		frappe.db.savepoint(self.checkpoint)
		self.addCleanup(self._restore)
		self.enterContext(patch.dict(frappe.conf, enable_parallel_workflow_approval=1))
		self.enterContext(patch.dict(frappe.flags, mute_emails=True))
		self.enterContext(patch("frappe.core.doctype.user.user.ask_pass_update"))
		# Leave the site's current notification configuration and Redis index alone.
		self.enterContext(patch.object(announcements, "settings", return_value=None))
		self.enterContext(patch.object(global_search, "sync_value_in_queue", global_search.sync_value))
		self.stamp = now_datetime().replace(microsecond=0)

	def _restore(self):
		frappe.db.rollback(save_point=self.checkpoint)
		frappe.db.value_cache.clear()
		frappe.cache.hdel("global_search", "search_priorities")
		for doctype in (NEWS, RATING, "Notification", "Workflow"):
			frappe.clear_cache(doctype=doctype)
		frappe.set_user(self.previous_user)

	def _user(self, label, *roles):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"news-{self.token}-{label}@example.invalid",
				"first_name": f"News {label}",
				"user_type": "System User",
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in roles],
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Notification Settings", user.name, "enable_email_notifications", 0)
		return user.name

	def _company(self, label):
		# Only the company Link and User Permission are exercised in this fixture.
		name = f"News {label} {self.token}"
		frappe.get_doc({"doctype": "Company", "name": name, "company_name": name}).db_insert()
		return name

	@cached_property
	def company(self):
		return self._company("operations")

	@cached_property
	def author(self):
		return self._user("author", AUTHOR)

	@cached_property
	def category_owner(self):
		return self._user("owner", CATEGORY_OWNER)

	@cached_property
	def reader(self):
		return self._user("reader", READER)

	@cached_property
	def another_reader(self):
		return self._user("reader-two", READER)

	def _restrict_company(self, user, company):
		frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Company", "for_value": company}
		).insert(ignore_permissions=True)

	def _category(self, owner=None, *, disabled=0):
		return (
			frappe.get_doc(
				{
					"doctype": CATEGORY,
					"category_title": f"Internal operations {frappe.generate_hash(length=8)}",
					"category_owner": owner or self.category_owner,
					"disabled": disabled,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _article(self, *, owner=None, topic=None, set_name=None, **values):
		params = {
			"doctype": NEWS,
			"headline": "Изменения в правилах обслуживания",
			"article": "<p>Условия обслуживания клиентов пересмотрены.</p>",
			"company": self.company,
			"topic": topic or self._category(),
			"priority": "Normal",
			"published_on": self.stamp - timedelta(minutes=1),
			"rating_visibility": "Private",
		} | values
		with workflow_source_user(owner or self.author):
			return frappe.get_doc(params).insert(set_name=set_name).name

	def _act(self, article, user, action, **params):
		with workflow_source_user(user):
			return api.apply_workflow({"doctype": NEWS, "name": article}, action, **params)

	def _approve(self, article, *, author=None, owner=None):
		self._act(article, author or self.author, REQUEST)
		self._act(article, owner or self.category_owner, APPROVE)

	def _cover(self, article, *, filename=None, private=1, content=None):
		if content is None:
			image = BytesIO()
			Image.new("RGB", (32, 24), color="#6b7884").save(image, format="PNG")
			content = image.getvalue()
		return frappe.get_doc(
			{
				"doctype": "File",
				"file_name": filename or f"cover-{self.token}.png",
				"attached_to_doctype": NEWS,
				"attached_to_name": article,
				"attached_to_field": "cover_image",
				"is_private": private,
				"content": content,
			}
		).insert(ignore_permissions=True)

	@contextmanager
	def _at(self, moment):
		with (
			patch.object(news, "now_datetime", return_value=moment),
			patch.object(announcements, "now_datetime", return_value=moment),
			patch.object(delivery, "now_datetime", return_value=moment),
		):
			yield

	def test_publication_widget_filters_category_and_dates_even_for_editors(self):
		from dinext_common.portal.editorial import published_articles

		topic = self._category()
		other = self._article()
		current = self._article(topic=topic)
		pinned = self._article(topic=topic, pinned=1)
		future = self._article(topic=topic, published_on=self.stamp + timedelta(days=1))
		expiring = self._article(topic=topic, publish_until=self.stamp + timedelta(hours=1))
		self._article(topic=topic)
		for item in (other, current, pinned, future, expiring):
			self._approve(item)
		for user in ("Administrator", self.author, self.reader):
			with workflow_source_user(user), self._at(self.stamp + timedelta(hours=1)):
				rows = published_articles("Dinext", {"category": topic})["items"]
				self.assertEqual([r.name for r in rows], [pinned, current])
				self.assertEqual(
					len(published_articles("Dinext", {"category": topic, "items": 1})["items"]), 1
				)
				self.assertIsNone(published_articles("Dinext", {"category": ["!=", topic]}))
		self._restrict_company(self.reader, self._company("separate"))
		with workflow_source_user(self.reader):
			self.assertFalse(published_articles("Dinext", {"category": topic})["items"])

	def test_publication_widget_reads_display_options_for_each_instance(self):
		from dinext_common.portal.editorial import published_articles

		topic = self._category()
		article = self._article(topic=topic, subtitle="Service hours and customer appointments")
		self._approve(article)
		with workflow_source_user(self.reader):
			list_view = published_articles("Dinext", {"category": topic, "display_mode": "retired"})
			self.assertEqual(list_view["display_mode"], "list")
			self.assertEqual(list_view["card_size"], "M")
			self.assertNotIn("subtitle", list_view["items"][0])
			self.assertNotIn("cover_url", list_view["items"][0])

			cards = published_articles(
				"Dinext", {"category": topic, "display_mode": "bento", "card_size": "S", "show_subtitle": 1}
			)
			self.assertEqual((cards["display_mode"], cards["card_size"]), ("bento", "S"))
			self.assertEqual(cards["items"][0]["subtitle"], "Service hours and customer appointments")
			self.assertNotIn("cover_url", cards["items"][0])

	def test_publication_pages_preserve_scope_order_and_limits(self):
		from dinext_common.portal import editorial

		topic = self._category()
		pinned = self._article(topic=topic, pinned=1, published_on=self.stamp - timedelta(days=2))
		older = self._article(topic=topic, published_on=self.stamp - timedelta(days=1))
		current = [self._article(topic=topic) for _ in range(2)]
		other = self._article()
		expired = self._article(topic=topic, publish_until=self.stamp)
		for name in (pinned, older, other, expired, *current):
			self._approve(name)
		with (
			workflow_source_user(self.reader),
			self._at(self.stamp),
			patch.object(editorial, "NEWS_PAGE_SIZE", 2),
		):
			ranked = [pinned, *sorted(current, reverse=True), older]
			widget = editorial.published_articles("Dinext", {"category": topic})
			self.assertEqual([row.name for row in widget["items"]], ranked[:2])
			next_page = editorial.get_published_articles_page(**widget["pagination"])
			self.assertEqual([row.name for row in next_page["items"]], ranked[2:])
			self.assertIsNone(next_page["next_cursor"])
			pinned_page = editorial.get_published_articles_page(
				[1, str(self.stamp - timedelta(days=2)), pinned], topic
			)
			self.assertEqual([row.name for row in pinned_page["items"]], ranked[1:3])
			limited = editorial.published_articles("Dinext", {"category": topic, "items": 3})
			self.assertEqual([row.name for row in limited["items"]], ranked[:3])
			self.assertIsNone(limited["pagination"])
			with self.assertRaises(frappe.ValidationError):
				editorial.get_published_articles_page([0, "invalid-date", "record"], topic)
		self._restrict_company(self.reader, self._company("unrelated"))
		with workflow_source_user(self.reader):
			page = editorial.get_published_articles_page(**widget["pagination"])
			self.assertFalse(page["items"])

	def test_publication_widget_applies_both_selections_to_every_page(self):
		from dinext_common.portal import editorial

		first, second, excluded = [self._category() for _ in range(3)]
		kind, another_kind = [
			frappe.get_doc(doctype="Publication Kind", kind_name=f"{label} {self.token}").insert().name
			for label in ("Bulletin", "Briefing")
		]
		pinned = self._article(topic=second, publication_kind=kind, pinned=1)
		regular = self._article(topic=first, publication_kind=kind)
		other_kind = self._article(topic=first, publication_kind=another_kind)
		other_category = self._article(topic=excluded, publication_kind=kind)
		for name in (pinned, regular, other_kind, other_category):
			self._approve(name)
		with (
			workflow_source_user(self.reader),
			self._at(self.stamp),
			patch.object(editorial, "NEWS_PAGE_SIZE", 1),
		):
			page = editorial.published_articles("Dinext", {
				"categories": [first, second],
				"publication_kinds": [kind],
			})
			self.assertEqual([row.name for row in page["items"]], [pinned])
			next_page = editorial.get_published_articles_page(**{
				key: frappe.as_json(value) if isinstance(value, list) else value
				for key, value in page["pagination"].items()
			})
			self.assertEqual([row.name for row in next_page["items"]], [regular])
			self.assertIsNone(next_page["next_cursor"])
			reset = editorial.published_articles("Dinext", {
				"category": first, "categories": [], "publication_kinds": [kind], "items": 10,
			})
			self.assertCountEqual([row.name for row in reset["items"]], [pinned, regular, other_category])

	def test_widget_rating_summary_respects_feedback_visibility(self):
		from dinext_common.portal import editorial

		topic = self._category()
		public = self._article(topic=topic, rating_visibility="Public", background_color="#293B53")
		private = self._article(topic=topic, rating_visibility="Private", pinned=1)
		for name in (public, private):
			self._approve(name)
			self._rating(name, self.reader, score=1)
			self._rating(name, self.another_reader, score=0.6)
		with patch.object(editorial, "NEWS_PAGE_SIZE", 1):
			for user, count, average in ((self.reader, 1, 5.0), (self.category_owner, 2, 4.0)):
				with workflow_source_user(user):
					options = {"category": topic}
					widget = editorial.published_articles("Dinext", options)
					self.assertNotIn("ratings", widget["items"][0])
					widget = editorial.published_articles("Dinext", options | {"show_ratings": 1})
					self.assertEqual(widget["items"][0].name, private)
					self.assertEqual(widget["items"][0].ratings, {"count": count, "average": average})
					page = editorial.get_published_articles_page(**widget["pagination"])
					self.assertEqual(page["items"][0].name, public)
					self.assertEqual(page["items"][0].ratings, {"count": 2, "average": 4.0})
					self.assertEqual(page["items"][0].background_color, "#293B53")
		with self.assertRaises(frappe.ValidationError):
			self._article(topic=topic, background_color="url(https://example.invalid)")

	def test_article_feedback_summary_and_reviews_follow_rating_permissions(self):
		from dinext_common.portal.news_ratings import get_article_feedback

		end = self.stamp + timedelta(hours=1)
		article = self._article(publish_until=end)
		self._approve(article)
		own = self._rating(article, self.reader, score=0.9, feedback="Удобный график")
		private = self._rating(article, self.another_reader, score=0.7, feedback="Личное уточнение")
		with workflow_source_user(self.reader):
			page = get_article_feedback(article)
			self.assertEqual(page["summary"], {"count": 1, "average": 4.5})
			self.assertEqual([item["name"] for item in page["items"]], [own])
			self.assertEqual(page["items"][0]["feedback"], "Удобный график")
			self.assertNotIn("owner", page["items"][0])
			self.assertEqual(page["current"]["name"], own)
			self.assertTrue(page["can_rate"])

			client.set_value(RATING, own, {"score": 1, "feedback": "График уточнили"})
			self.assertEqual(get_article_feedback(article)["summary"], {"count": 1, "average": 5.0})
		with workflow_source_user(self.category_owner):
			page = get_article_feedback(article)
			self.assertEqual(page["summary"], {"count": 2, "average": 4.25})
			self.assertEqual({item["name"] for item in page["items"]}, {own, private})
			self.assertIsNone(page["current"])
		with self._at(end):
			with workflow_source_user(self.category_owner):
				self.assertFalse(get_article_feedback(article)["can_rate"])
			with workflow_source_user(self.reader), self.assertRaises(frappe.PermissionError):
				get_article_feedback(article)
			with workflow_source_user(self.reader), self.assertRaises(frappe.PermissionError):
				client.set_value(RATING, own, {"score": 0.5, "feedback": "Поздняя оценка"})
		self.assertEqual(frappe.db.get_value(RATING, own, "feedback"), "График уточнили")

	def test_article_feedback_pages_keep_the_full_summary_and_order(self):
		from dinext_common.portal import news_ratings

		article = self._article(rating_visibility="Public")
		self._approve(article)
		names = [
			self._rating(article, user, score=score)
			for user, score in (
				(self.reader, 1),
				(self.another_reader, 0.8),
				(self._user("third-evaluator", READER), 0.6),
			)
		]
		for name in names:
			frappe.db.set_value(RATING, name, "creation", self.stamp, update_modified=False)

		with workflow_source_user(self.reader), patch.object(news_ratings, "PAGE_SIZE", 2):
			expected = sorted(names, reverse=True)
			page = news_ratings.get_article_feedback(article)
			self.assertEqual([row["name"] for row in page["items"]], expected[:2])
			self.assertEqual(page["summary"], {"count": 3, "average": 4.0})
			more = news_ratings.get_article_feedback(article, page["next_cursor"])
			self.assertEqual([row["name"] for row in more["items"]], expected[2:])
			self.assertIsNone(more["next_cursor"])
			with self.assertRaises(frappe.ValidationError):
				news_ratings.get_article_feedback(article, ["incomplete"])

	def test_cover_download_and_widget_follow_the_publication_window_and_company(self):
		from dinext_common.portal.editorial import published_articles

		topic = self._category()
		start = self.stamp + timedelta(hours=1)
		end = start + timedelta(hours=1)
		name = self._article(topic=topic, published_on=start, publish_until=end)
		with workflow_source_user(self.author):
			cover = self._cover(name)
			doc = frappe.get_doc(NEWS, name)
			doc.cover_image = cover.file_url
			doc.save()
		self._approve(name)
		self._restrict_company(self.another_reader, self._company("another"))
		options = {"category": topic, "show_image": 1}
		with workflow_source_user(self.reader), self._at(self.stamp):
			self.assertIsNone(find_file_by_url(cover.file_url, cover.name))
			self.assertFalse(published_articles("Dinext", options)["items"])
		with workflow_source_user(self.reader), self._at(start):
			row = published_articles("Dinext", options)["items"][0]
			self.assertNotIn("subtitle", row)
			self.assertNotIn("cover_image", row)
			self.assertEqual(parse_qs(urlsplit(row.cover_url).query), {"fid": [cover.name]})
			self.assertEqual(find_file_by_url(cover.file_url, cover.name).name, cover.name)
			doc = frappe.get_doc(NEWS, name)
			doc.run_method("onload")
			self.assertEqual(doc.get_onload().cover_url, row.cover_url)
		with workflow_source_user(self.another_reader), self._at(start):
			self.assertIsNone(find_file_by_url(cover.file_url, cover.name))
			self.assertFalse(published_articles("Dinext", options)["items"])
		with workflow_source_user(self.reader), self._at(end):
			self.assertIsNone(find_file_by_url(cover.file_url, cover.name))

	def test_temporary_cover_is_bound_to_the_saved_article_and_protected_during_review(self):
		from frappe.desk.form.save import savedocs

		topic = self._category()
		temporary = f"new-corporate-news-{self.token}"
		with (
			workflow_source_user(self.author),
			patch.object(frappe.local, "response", frappe._dict(docs=[]), create=True),
		):
			cover = self._cover(temporary)
			savedocs(
				frappe.as_json(
					{
						"doctype": NEWS,
						"__islocal": 1,
						"name": temporary,
						"topic": topic,
						"headline": "Procedure for visitor passes",
						"article": "<p>Reception now prepares visitor passes at the main desk.</p>",
						"subtitle": "Building access",
						"cover_image": cover.file_url,
						"published_on": self.stamp,
					}
				),
				"Save",
			)
			name = frappe.db.get_value("File", cover.name, "attached_to_name")
			self.assertNotEqual(name, temporary)
			with self.assertRaises(frappe.ValidationError):
				self._article(topic=topic, cover_image=cover.file_url)
		self._act(name, self.author, REQUEST)
		with workflow_source_user(self.author):
			doc = frappe.get_doc(NEWS, name)
			doc.subtitle = "Revised building access"
			with self.assertRaises(frappe.ValidationError):
				doc.save()
		self._act(name, self.category_owner, APPROVE)
		self.assertEqual(frappe.db.get_value(NEWS, name, "subtitle"), "Building access")
		self.assertFalse(frappe.copy_doc(frappe.get_doc(NEWS, name), ignore_no_copy=False).cover_image)
		with workflow_source_user(self.author), self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("File", cover.name)

	def test_only_a_private_image_can_be_attached_as_a_cover(self):
		article = self._article()
		with workflow_source_user(self.author):
			with self.assertRaises(frappe.ValidationError):
				self._cover(article, private=0)
			with self.assertRaises(frappe.ValidationError):
				self._cover(article, filename=f"notes-{self.token}.txt", content=b"Appointment notes")

	def test_existing_approval_task_survives_the_new_optional_fields(self):
		article = self._article()
		meta = frappe.get_meta(NEWS)
		previous_fields = [df for df in meta.fields if df.fieldname not in {"subtitle", "cover_image"}]
		with patch.object(meta, "fields", previous_fields):
			self._act(article, self.author, REQUEST)
		task = frappe.db.get_value(
			"Workflow Task", {"reference_doctype": NEWS, "reference_name": article, "status": "Working"}
		)
		self.assertTrue(task)
		self._act(article, self.category_owner, APPROVE)
		self.assertEqual(frappe.db.get_value(NEWS, article, "docstatus"), 1)
		self.assertEqual(frappe.db.get_value("Workflow Task", task, "status"), "Completed")

	def test_record_visits_only_when_enabled_and_visible(self):
		from dinext_common.portal import news_reports as reports

		name = self._article()
		self._approve(name)
		filters = {"publication": name, "from_date": self.stamp.date(), "to_date": self.stamp.date()}
		with workflow_source_user(self.reader):
			self.assertFalse(reports.record_opening(name, "a" * 32))
			with self.assertRaises(frappe.PermissionError):
				reports.analytics(filters)
		self.assertIsNone(reports.analytics(filters)[1][0]["openings"])
		with patch.object(reports, "recording_since", return_value=self.stamp):
			with workflow_source_user(self.reader):
				for token in ("a", "a", "b"):
					reports.record_opening(name, token * 32)
			with workflow_source_user(self.another_reader):
				reports.record_opening(name, "b" * 32)
			with workflow_source_user(self.author):
				row = reports.analytics(filters)[1][0]
				self.assertEqual((row["openings"], row["readers"]), (3, 2))
			with workflow_source_user(self._user("unrelated", AUTHOR)):
				self.assertFalse(reports.analytics(filters)[1])
			draft = self._article()
			with self.assertRaises(frappe.PermissionError):
				reports.record_opening(draft, "a" * 32)

	def test_install_links_states_after_workflow_without_replacing_site_choices(self):
		from dinext_common.portal.news_setup import ensure_publication_settings

		settings = frappe.get_single("Publication Settings")
		for field in ("draft_state", "review_state", "revision_state"):
			self.assertFalse(settings.meta.get_field(field).default)
		self.assertEqual(
			(settings.draft_state, settings.review_state, settings.revision_state), ("Draft", PENDING, REVISE)
		)
		settings.warning_days = 12
		settings.revision_state = None
		settings.save()
		ensure_publication_settings()
		current = frappe.get_single("Publication Settings")
		self.assertFalse(current.revision_state)
		self.assertEqual(cint(current.warning_days), 12)
		self.assertFalse(cint(current.record_openings))

	def test_editorial_schedule_respects_custom_settings_and_disabled_kinds(self):
		from dinext_common.portal import news_reports as reports
		from dinext_common.portal import publication_catalog

		kind = frappe.get_doc({"doctype": "Publication Kind", "kind_name": self.token}).insert()
		topic = self._category()
		name = self._article(
			topic=topic, publication_kind=kind.name, publish_until=self.stamp + timedelta(days=5)
		)
		draft = self._article(topic=topic)
		self._approve(name)
		kind.disabled = 1
		kind.save()
		publication_catalog.install()
		self.assertTrue(frappe.db.get_value("Publication Kind", kind.name, "disabled"))
		with self.assertRaises(frappe.ValidationError):
			self._article(topic=topic, publication_kind=kind.name)
		settings = frappe.get_single(reports.SETTINGS)
		settings.warning_days = 2
		settings.revision_state, settings.draft_state = settings.draft_state, settings.revision_state
		get_cached_doc = frappe.get_cached_doc

		def site_settings(doctype, *args, **kwargs):
			return settings if doctype == reports.SETTINGS else get_cached_doc(doctype, *args, **kwargs)

		with workflow_source_user(self.author), patch.object(frappe, "get_cached_doc", site_settings):
			self.assertFalse(reports.plan({"topic": topic, "queue": "Expiring Soon"})[1])
			self.assertEqual(
				[r.name for r in reports.plan({"topic": topic, "queue": "For Revision"})[1]], [draft]
			)
			events = reports.calendar_events(
				str(self.stamp.date()),
				str(self.stamp.date() + timedelta(days=1)),
				[[NEWS, "topic", "=", topic]],
			)
			self.assertIn((name, 1), [(r["name"], r["docstatus"]) for r in events])
		with workflow_source_user(self.reader), self.assertRaises(frappe.PermissionError):
			reports.calendar_events(str(self.stamp.date()), str(self.stamp.date() + timedelta(days=1)))

	def test_analytics_counts_only_visible_discussions_and_current_votes(self):
		from dinext_common.portal import news_reports as reports

		name = self._article()
		self._approve(name)
		self._post_comment(name, self.reader, "Изменения учтены.")
		if frappe.get_meta("Comment").has_field("custom_visibility"):
			private = self._post_comment(
				name, self.reader, "Личная запись.", custom_visibility="Visible to only you"
			)
			self._post_comment(name, self.reader, "Уточнение.", custom_reply_to=private)
		rating = self._rating(name, self.reader)
		self._rating(name, self.another_reader, score=0.6)
		with workflow_source_user(self.reader):
			vote = frappe.get_doc(RATING, rating)
			vote.score = 1
			vote.save()
		for user in (self.author, self.category_owner):
			with workflow_source_user(user):
				row = reports.analytics({"publication": name})[1][0]
				self.assertEqual((row.comments, row.ratings, row.average), (1, 2, 4.0))

	def test_coverage_distinguishes_missing_history_from_a_gap(self):
		from dinext_common.portal import news_reports as reports

		topic = self._category()
		name = self._article(topic=topic)
		# Frappe suppresses Version in tests. Exercise real submit history only for this document.
		controller = type(frappe.get_doc(NEWS, name))
		save_version = controller.save_version

		def record_version(doc):
			doc.flags.ignore_version = False
			save_version(doc)

		with patch.object(controller, "save_version", record_version):
			self._approve(name)
		filters = {"topic": topic, "from_date": self.stamp.date(), "to_date": self.stamp.date()}
		with workflow_source_user(self.author), self.assertRaises(frappe.PermissionError):
			reports.coverage(filters)
		with workflow_source_user(self.category_owner):
			self.assertFalse(reports.coverage(filters)[1])
		previous = self.stamp.date() - timedelta(days=2)
		self.assertEqual(
			reports.coverage(dict(filters, from_date=previous, to_date=previous))[1][0]["days"], 1
		)
		frappe.db.delete("Version", {"ref_doctype": NEWS, "docname": name})
		self.assertIsNone(reports.coverage(filters)[1][0]["days"])
		with (
			workflow_source_user(self._user("other-owner", CATEGORY_OWNER)),
			self.assertRaises(frappe.PermissionError),
		):
			reports.coverage(filters)

	def test_editorial_dashboard_respects_management_and_active_queues(self):
		from dinext_common.dinext_dashboard.api import get_dashboard
		from dinext_common.portal import editorial
		from dinext_common.portal import news_reports as reports

		topic = self._category()
		name = self._article(topic=topic)
		filters = {"topic": topic}
		with workflow_source_user(self.reader):
			with self.assertRaises(frappe.PermissionError):
				get_dashboard("News and Articles")
			with self.assertRaises(frappe.PermissionError):
				reports.plan(filters)
			workspace = frappe.get_cached_doc("Workspace", editorial.WORKSPACE)
			with patch.object(editorial, "MARKER", f"custom_{self.token}"):
				self.assertIsNone(editorial.workspace_permission(workspace, "read"))
		with workflow_source_user(self.author):
			workspace = get_dashboard("News and Articles")
			self.assertIn("news-activity", [w["id"] for w in workspace["widgets"]])
			self.assertEqual([r.name for r in reports.plan(dict(filters, queue="Drafts"))[1]], [name])
		self._act(name, self.author, REQUEST)
		with workflow_source_user(self.category_owner):
			self.assertEqual(
				[r.name for r in reports.plan(dict(filters, queue="Awaiting My Decision"))[1]], [name]
			)
		self._act(name, self.category_owner, APPROVE)
		with workflow_source_user(self.author):
			self.assertEqual([r.name for r in reports.plan(dict(filters, queue="Published"))[1]], [name])
		with workflow_source_user(self._user("other-editor", AUTHOR)):
			self.assertFalse(reports.plan(filters)[1])

	def _status(self, article):
		return frappe.db.get_value(NEWS, article, ["workflow_state", "docstatus"])

	def _waiting_approvers(self, article):
		return frappe.get_all(
			"Workflow Task",
			filters={
				"reference_doctype": NEWS,
				"reference_name": article,
				"status": "Working",
				"round_status": "Open",
			},
			pluck="approver",
		)

	def _assert_read(self, article, user, *, can_read):
		with workflow_source_user(user):
			doc = frappe.get_doc(NEWS, article)
			self.assertEqual(bool(doc.has_permission("read")), can_read)
			self.assertEqual(
				frappe.get_list(NEWS, filters={"name": article}, pluck="name"), [article] if can_read else []
			)
			if can_read:
				self.assertEqual(client.get(NEWS, article)["name"], article)
			else:
				with self.assertRaises(frappe.PermissionError):
					client.get(NEWS, article)

	def _rating(self, article, user, *, score=0.8, feedback="Полезное уточнение"):
		with workflow_source_user(user):
			return (
				frappe.get_doc(
					{
						"doctype": RATING,
						"publication": article,
						"score": score,
						"feedback": feedback,
					}
				)
				.insert()
				.name
			)

	def test_shared_publications_keep_scope_in_strict_company_mode(self):
		from dinext_common.portal.editorial import published_articles

		other = self._company("other")
		topic = self._category()
		shared = self._article(topic=topic, company=None)
		local = self._article(topic=topic)
		foreign = self._article(topic=topic, company=other)
		for article in (shared, local, foreign):
			self._approve(article)
		self._restrict_company(self.reader, self.company)
		self._restrict_company(self.another_reader, other)
		self.assertFalse(frappe.db.get_value(NEWS, shared, "company"))

		system_settings = frappe.get_system_settings
		with patch.object(
			frappe,
			"get_system_settings",
			side_effect=lambda key=None: (
				1 if key == "apply_strict_user_permissions" else system_settings(key)
			),
		):
			for user, own, denied in ((self.reader, local, foreign), (self.another_reader, foreign, local)):
				self._assert_read(shared, user, can_read=True)
				self._assert_read(own, user, can_read=True)
				self._assert_read(denied, user, can_read=False)
				with workflow_source_user(user):
					feed = published_articles("My Company", {"category": topic})["items"]
					self.assertEqual({item.name for item in feed}, {shared, own})
					self.assertTrue(
						announcements.audience_allowed(
							frappe._dict(company_field="company", required_role=READER),
							frappe.get_doc(NEWS, shared),
							user,
						)
					)

	def test_company_changes_check_saved_and_selected_company(self):
		other = self._company("unavailable")
		owned = self._article()
		outside = self._article(company=other)
		self._restrict_company(self.author, self.company)
		with workflow_source_user(self.author):
			own_doc = frappe.get_doc(NEWS, owned)
			own_doc.company = other
			with self.assertRaises(frappe.PermissionError):
				own_doc.save()
			foreign_doc = frappe.get_doc(NEWS, outside)
			foreign_doc.company = ""
			with self.assertRaises(frappe.PermissionError):
				foreign_doc.save()
			own_doc.company = ""
			own_doc.save()
			self.assertFalse(frappe.db.get_value(NEWS, owned, "company"))

	def test_standard_doctypes_and_default_roles_are_installed(self):
		for doctype in (
			NEWS,
			CATEGORY,
			RATING,
			"Publication Kind",
			"Publication Settings",
			announcements.SETTINGS,
			delivery.QUEUE,
		):
			with self.subTest(doctype=doctype):
				meta = frappe.get_meta(doctype)
				self.assertEqual(cint(meta.custom), 0)
				self.assertEqual(meta.module, "Dinext Portal")
		self.assertTrue(frappe.get_meta(NEWS).is_submittable)
		self.assertEqual(frappe.get_meta(NEWS).get_field("topic").options, CATEGORY)
		self.assertEqual(frappe.get_meta(CATEGORY).get_field("category_owner").options, "User")
		self.assertEqual(frappe.get_meta(RATING).get_field("publication").options, NEWS)
		for role in (AUTHOR, CATEGORY_OWNER, READER):
			self.assertTrue(frappe.db.exists("Role", role))

	def test_category_owner_is_required_only_after_enabling(self):
		rubric = frappe.get_doc(
			{
				"doctype": CATEGORY,
				"category_title": f"Branch services {self.token}",
				"disabled": 1,
			}
		).insert()
		self.assertFalse(rubric.category_owner)
		rubric.disabled = 0
		with self.assertRaises(frappe.MandatoryError):
			rubric.save()
		rubric.reload()
		rubric.disabled = 0
		rubric.category_owner = self._user("category-steward")
		rubric.save()
		self.assertFalse(rubric.disabled)

	def test_first_install_catalogs_include_the_starter_records(self):
		if frappe.local.site != "ci.test":
			# The main local site is an existing installation with its own catalog.
			return
		categories = {
			"Company and Strategy",
			"People and Culture",
			"Policies and Processes",
			"Benefits and Support",
			"Learning and Development",
			"Workplace and Services",
			"Company Events",
		}
		for title in categories:
			rubric = frappe.get_doc(CATEGORY, {"category_title": title})
			self.assertTrue(rubric.disabled)
			self.assertFalse(rubric.category_owner)
		for title in ("News", "Article", "Announcement", "Instruction"):
			self.assertFalse(frappe.get_doc("Publication Kind", {"kind_name": title}).disabled)
		article = frappe.get_doc(NEWS, welcome_article.RECORD_NAME)
		self.assertTrue(news.is_published(article))
		self.assertEqual(article.workflow_state, "News Approved")
		self.assertEqual(article.topic, welcome_article.RECORD_NAME)
		self.assertEqual(article.category_owner, "Administrator")
		self.assertTrue(article.cover_image.startswith("/private/files/"))
		self.assertIn('href="https://docs.dinext.ru/"', article.article)
		self.assertFalse(frappe.db.exists("DefaultValue", {"parent": "__default", "defkey": welcome_article.SETUP_REVISION_KEY}))

	def test_welcome_article_install_submits_once_before_the_editorial_workflow(self):
		name = f"welcome-{self.token}"
		meta_class = type(frappe.get_meta(NEWS))
		get_workflow = meta_class.get_workflow
		install_time = self.stamp + timedelta(hours=10)
		with (
			patch.object(welcome_article, "RECORD_NAME", name),
			patch.object(welcome_article, "CATEGORY_TITLE", f"Getting started {self.token}"),
			patch.object(meta_class, "get_workflow", lambda meta: None if meta.name == NEWS else get_workflow(meta)),
			patch.object(welcome_article, "now_datetime", return_value=install_time),
			patch.object(frappe, "is_setup_complete", return_value=False),
			patch.dict(frappe.flags, in_install="dinext_common"),
		):
			welcome_article.install()
			article = frappe.get_doc(NEWS, name)
			welcome_article.install()

		self.assertTrue(news.is_published(article, now=install_time))
		self.assertFalse(news.is_published(article, now=self.stamp))
		self.assertFalse(article.company)
		self.assertEqual(article.modified, frappe.db.get_value(NEWS, name, "modified"))
		self.assertEqual(frappe.db.count("File", {
			"attached_to_doctype": NEWS, "attached_to_name": name, "attached_to_field": "cover_image",
			"is_private": 1,
		}), 1)
		self.assertFalse(frappe.db.exists("Workflow Task", {"reference_doctype": NEWS, "reference_name": name}))

		get_single = frappe.get_single
		settings = frappe._dict(time_zone="America/New_York", language="ru")
		with (
			patch.object(welcome_article, "RECORD_NAME", name),
			patch.object(welcome_article, "get_datetime_in_timezone", return_value=self.stamp) as site_clock,
			patch.object(frappe, "get_single", side_effect=lambda doctype: settings if doctype == "System Settings" else get_single(doctype)),
		):
			welcome_article.complete_setup()
			article.reload()
			welcome_article.complete_setup()

		site_clock.assert_called_once_with("America/New_York")
		self.assertTrue(news.is_published(article, now=self.stamp))
		self.assertTrue(article.has_permission("read", user=self.reader))
		self.assertFalse(article.has_permission("read", user="Guest"))
		self.assertEqual(article.headline, "Первые шаги в Dinext")
		self.assertIn('href="https://docs.dinext.ru/docs"', article.article)
		self.assertEqual(article.modified, frappe.db.get_value(NEWS, name, "modified"))
		self.assertFalse(frappe.db.exists("DefaultValue", {"parent": "__default", "defkey": welcome_article.SETUP_REVISION_KEY}))

	def test_syncing_doctype_metadata_does_not_load_announcement_settings(self):
		with (
			patch.dict(frappe.flags, in_import=True),
			patch.object(announcements, "settings") as loader,
		):
			announcements.on_source_change(frappe._dict(doctype="DocType"))
		loader.assert_not_called()

	def test_administrator_can_create_and_send_news_for_category_approval(self):
		article = self._article(owner="Administrator")
		self.assertEqual(self._status(article), ("Draft", 0))
		self.assertEqual(self._waiting_approvers(article), ["Administrator"])
		self._act(article, "Administrator", REQUEST)
		self.assertEqual(self._status(article), (PENDING, 0))
		self.assertEqual(self._waiting_approvers(article), [self.category_owner])
		self._act(article, self.category_owner, APPROVE)
		self.assertEqual(self._status(article), ("News Approved", 1))

	def test_first_save_reports_a_workflow_that_cannot_assign_an_author(self):
		author, topic, company = self.author, self._category(), self.company
		messages = []
		response = frappe._dict()
		with (
			patch.object(engine, "_eligible_approvers", return_value=[]),
			patch.object(frappe.local, "message_log", messages),
			patch.object(frappe.local, "response", response, create=True),
			self.assertRaises(engine.NoEligibleApproversError) as rejected,
		):
			self._article(owner=author, topic=topic, company=company)
		self.assertEqual(response.workflow_error, rejected.exception.details)
		self.assertEqual(messages[-1].title, frappe._("Workflow action was not applied"))
		self.assertEqual(messages[-1].message, frappe.utils.escape_html(str(rejected.exception)))

	def test_owner_approves_their_category_and_retry_keeps_one_submission(self):
		other_owner = self._user("other-owner", CATEGORY_OWNER)
		article = self._article()
		self._assert_read(article, self.reader, can_read=False)
		self._act(article, self.author, REQUEST)
		self.assertEqual(self._status(article), (PENDING, 0))
		self.assertEqual(frappe.db.get_value(NEWS, article, "category_owner"), self.category_owner)
		self.assertEqual(self._waiting_approvers(article), [self.category_owner])
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			self._act(article, other_owner, APPROVE)
		self._assert_read(article, self.reader, can_read=False)
		request_id = frappe.generate_hash(length=20)
		first = self._act(article, self.category_owner, APPROVE, request_id=request_id)
		second = self._act(article, self.category_owner, APPROVE, request_id=request_id)
		self.assertTrue(first["transitioned"])
		self.assertTrue(second["transitioned"])
		self.assertEqual(self._status(article), ("News Approved", 1))
		self._assert_read(article, self.reader, can_read=True)

	def test_return_requires_a_comment_and_can_be_resubmitted(self):
		article = self._article()
		self._act(article, self.author, REQUEST)
		with self.assertRaises(frappe.ValidationError):
			self._act(article, self.category_owner, RETURN)
		self.assertEqual(self._status(article), (PENDING, 0))
		self._act(article, self.category_owner, RETURN, comment="Уточните время начала.")
		self.assertEqual(self._status(article), (REVISE, 0))
		with workflow_source_user(self.author):
			doc = frappe.get_doc(NEWS, article)
			doc.headline = "Новое время приёма обращений"
			doc.save()
		self._approve(article)
		self._assert_read(article, self.reader, can_read=True)

	def test_self_approval_is_explicit_and_cannot_be_replaced_by_submit(self):
		owner_author = self._user("owner-author", AUTHOR, CATEGORY_OWNER)
		article = self._article(owner=owner_author, topic=self._category(owner_author))
		self._act(article, owner_author, REQUEST)
		with workflow_source_user(owner_author):
			with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
				frappe.get_doc(NEWS, article).submit()
		self.assertEqual(self._status(article), (PENDING, 0))
		self._act(article, owner_author, APPROVE)
		self.assertEqual(self._status(article), ("News Approved", 1))

	def test_disabled_category_or_owner_blocks_new_approval(self):
		inactive = self._user("unavailable", CATEGORY_OWNER)
		topic = self._category(inactive)
		article = self._article(topic=topic)
		frappe.db.set_value("User", inactive, "enabled", 0)
		frappe.clear_cache(user=inactive)
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			self._act(article, self.author, REQUEST)
		self.assertEqual(self._status(article), ("Draft", 0))
		active_topic = self._category()
		other_article = self._article(topic=active_topic)
		category = frappe.get_doc(CATEGORY, active_topic)
		category.disabled = 1
		category.save()
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			self._act(other_article, self.author, REQUEST)
		self.assertEqual(self._status(other_article), ("Draft", 0))

	def test_current_owner_replaces_previous_owner_for_pending_approval(self):
		topic = self._category()
		article = self._article(topic=topic)
		self._act(article, self.author, REQUEST)
		replacement = self._user("replacement-owner", CATEGORY_OWNER)
		category = frappe.get_doc(CATEGORY, topic)
		category.category_owner = replacement
		category.save()
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			self._act(article, self.category_owner, APPROVE)
		self._act(article, replacement, APPROVE)
		self.assertEqual(self._status(article), ("News Approved", 1))

	def test_assignment_is_enough_for_a_desk_owner_and_is_scoped(self):
		from dinext_common.portal import news_reports

		role = (
			frappe.get_doc(
				{
					"doctype": "Role",
					"role_name": f"Office services {self.token}",
					"desk_access": 1,
				}
			)
			.insert()
			.name
		)
		previous = self._user("previous-steward", role)
		steward = self._user("assigned-steward", role)
		unrelated = self._user("other-staff", role)
		topic = self._category(previous)
		article = self._article(topic=topic)
		their_article = self._article()
		self._approve(their_article)
		self._act(article, self.author, REQUEST)
		with workflow_source_user(previous):
			tasks = api.get_personal_queue({"reference_name": article})
			self.assertEqual(len(tasks), 1)
			previous_round = tasks[0].approval_round_id

		category = frappe.get_doc(CATEGORY, topic)
		category.category_owner = steward
		category.save()
		with workflow_source_user(steward):
			self.assertNotIn(CATEGORY_OWNER, frappe.get_roles())
			tasks = api.get_personal_queue({"reference_name": article})
			self.assertEqual(len(tasks), 1)
			self.assertNotEqual(tasks[0].approval_round_id, previous_round)
			self.assertEqual([row.name for row in news_reports.editorial_rows()], [article])
			self.assertFalse(frappe.has_permission(NEWS, "create"))
			self.assertFalse(frappe.has_permission(NEWS, doc=their_article))
			self.assertEqual(frappe.get_list(NEWS, pluck="name"), [article])
			outside_category = frappe.get_doc(NEWS, their_article)
			outside_category.topic = topic
			self.assertFalse(outside_category.has_permission("write"))
			self.assertFalse(outside_category.has_permission("cancel"))
		with workflow_source_user(unrelated):
			self.assertFalse(frappe.has_permission(NEWS, doc=article))
			self.assertFalse(frappe.has_permission(NEWS, doc=their_article))
			self.assertEqual(frappe.get_list(NEWS), [])
			with self.assertRaises(frappe.PermissionError):
				news_reports.editorial_rows()
		with workflow_source_user(previous):
			self.assertFalse(api.get_personal_queue({"reference_name": article}))

		self._act(article, steward, APPROVE)
		self.assertEqual(self._status(article), ("News Approved", 1))

	def test_stock_labels_use_the_viewer_language_and_kind_context(self):
		from dinext_common.portal import publication_catalog as catalog

		with patch.object(frappe.local, "lang", "ru"):
			self.assertEqual(
				catalog.translate_title(CATEGORY, "Company and Strategy"), "Компания и стратегия"
			)
			self.assertEqual(catalog.translate_title(catalog.KIND, "Article"), "Статья")
			self.assertEqual(catalog.translate_title(catalog.KIND, "Instruction"), "Инструкция")
			self.assertEqual(catalog.translate_title(CATEGORY, "Operating policies"), "Operating policies")
		with patch.object(frappe.local, "lang", "en"):
			self.assertEqual(
				catalog.translate_title(CATEGORY, "Company and Strategy"), "Company and Strategy"
			)
			self.assertEqual(catalog.translate_title(catalog.KIND, "Статья"), "Article")

	def test_edited_titles_keep_article_references_and_widget_filters(self):
		from dinext_common.portal import news_reports
		from dinext_common.portal.editorial import published_articles

		topic = self._category()
		kind = frappe.get_doc(
			{
				"doctype": "Publication Kind",
				"kind_name": f"Procedures {self.token}",
			}
		).insert()
		article = self._article(topic=topic, publication_kind=kind.name)
		self._approve(article)
		frappe.get_doc(CATEGORY, topic).save()
		category = frappe.get_doc(CATEGORY, topic)
		category.category_title = f"Office procedures {self.token}"
		category.save()
		kind.kind_name = f"Internal instructions {self.token}"
		kind.save()
		listed = published_articles(None, {"category": topic})["items"]
		self.assertEqual(
			[(row.name, row.topic_label) for row in listed], [(article, category.category_title)]
		)
		reported = news_reports.managed({"topic": topic, "publication_kind": kind.name})
		self.assertEqual(
			[(row.name, row.publication_kind_label) for row in reported], [(article, kind.kind_name)]
		)

	def test_window_is_start_inclusive_end_exclusive_and_cancellation_is_immediate(self):
		start = self.stamp + timedelta(hours=1)
		end = start + timedelta(hours=1)
		article = self._article(published_on=start, publish_until=end)
		self._approve(article)
		for moment, visible in (
			(start - timedelta(seconds=1), False),
			(start, True),
			(end - timedelta(seconds=1), True),
			(end, False),
		):
			with self.subTest(moment=moment), self._at(moment):
				self._assert_read(article, self.reader, can_read=visible)
				self._assert_read(article, self.author, can_read=True)
		permanent = self._article()
		self._approve(permanent)
		with self._at(self.stamp + timedelta(days=10)):
			self._assert_read(permanent, self.reader, can_read=True)
			with workflow_source_user(self.category_owner):
				frappe.get_doc(NEWS, permanent).cancel()
			self.assertEqual(self._status(permanent)[1], 2)
			self._assert_read(permanent, self.reader, can_read=False)
		for finish in (start, start - timedelta(seconds=1)):
			with self.subTest(finish=finish), self.assertRaises(frappe.ValidationError):
				self._article(published_on=start, publish_until=finish)

	def test_client_role_can_read_but_company_permissions_still_apply(self):
		from frappe.model.meta import load_meta

		get_meta = frappe.get_meta

		def effective_meta(doctype, *args, **kwargs):
			if doctype in (NEWS, RATING):
				# The permission rows belong to this test's transaction.
				return load_meta(doctype)
			return get_meta(doctype, *args, **kwargs)

		self.enterContext(patch.object(frappe, "get_meta", effective_meta))
		role = f"News site readers {self.token}"
		frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert()
		add_permission(NEWS, role, ptype="read")
		add_permission(RATING, role, ptype="read")
		same_company = self._user("custom-reader", role)
		other_company = self._user("company-limited", role)
		desk_role = f"Office dispatchers {self.token}"
		frappe.get_doc({"doctype": "Role", "role_name": desk_role, "desk_access": 1}).insert()
		desk_only = self._user("office-dispatcher", desk_role)
		self._restrict_company(same_company, self.company)
		self._restrict_company(other_company, self._company("different"))
		article = self._article(rating_visibility="Public")
		self._approve(article)
		rating = self._rating(article, self.reader)
		self.assertNotIn(READER, frappe.get_roles(same_company))
		self._assert_read(article, same_company, can_read=True)
		self._assert_read(article, other_company, can_read=False)
		self._assert_read(article, desk_only, can_read=False)
		with workflow_source_user(desk_only):
			self.assertEqual(frappe.get_list(NEWS, filters={"name": article}), [])
			self.assertEqual(frappe.get_list(RATING, filters={"name": rating}), [])
		with workflow_source_user(same_company):
			self.assertEqual(client.get(RATING, rating)["name"], rating)
		with workflow_source_user(other_company):
			with self.assertRaises(frappe.PermissionError):
				client.get(RATING, rating)

	def test_rating_privacy_filters_rows_and_preserves_one_editable_vote(self):
		private_article = self._article()
		public_article = self._article(rating_visibility="Public")
		for article in (private_article, public_article):
			self._approve(article)
		private_rating = self._rating(private_article, self.reader)
		public_rating = self._rating(public_article, self.reader)
		another_owner = self._user("reader-owner", CATEGORY_OWNER, READER)
		outside = self._user("without-license")
		with workflow_source_user(self.another_reader):
			self.assertEqual(client.get(RATING, public_rating)["feedback"], "Полезное уточнение")
			with self.assertRaises(frappe.PermissionError):
				client.get(RATING, private_rating)
			with self.assertRaises(frappe.PermissionError):
				doc = frappe.get_doc(RATING, public_rating)
				doc.feedback = "Изменение чужого отзыва"
				doc.save()
		for user in (
			self.reader,
			self.author,
			self.category_owner,
			self.another_reader,
			another_owner,
			outside,
		):
			authorized = user in {self.reader, self.author, self.category_owner}
			with self.subTest(user=user, authorized=authorized), workflow_source_user(user):
				if not frappe.has_permission(RATING, "read"):
					self.assertFalse(authorized)
					continue
				self.assertEqual(
					bool(frappe.get_doc(RATING, private_rating).has_permission("read")), authorized
				)
				filters = {"name": private_rating}
				self.assertEqual(
					frappe.get_list(RATING, filters=filters, fields=["count(name) as total"])[0].total,
					int(authorized),
				)
				self.assertEqual(
					frappe.get_list(RATING, filters=filters, pluck="name"),
					[private_rating] if authorized else [],
				)
		with self.assertRaises((frappe.DuplicateEntryError, frappe.ValidationError)):
			self._rating(private_article, self.reader, score=1.0)
		# A second request can reach the storage boundary after passing its duplicate check.
		duplicate = frappe.get_doc(RATING, private_rating).as_dict()
		duplicate["name"] = frappe.generate_hash(length=10)
		frappe.db.savepoint("news_rating_conflict")
		try:
			with self.assertRaises(frappe.UniqueValidationError):
				frappe.get_doc(duplicate).db_insert()
		finally:
			frappe.db.rollback(save_point="news_rating_conflict")
		with workflow_source_user(self.reader):
			review = frappe.get_doc(RATING, private_rating)
			review.score = 0.6
			review.save()
		self.assertAlmostEqual(frappe.db.get_value(RATING, private_rating, "score"), 0.6)
		self.assertEqual(frappe.db.count(RATING, {"publication": private_article, "owner": self.reader}), 1)
		with (
			workflow_source_user(self.category_owner),
			self.assertRaises((frappe.PermissionError, frappe.UpdateAfterSubmitError)),
		):
			article = frappe.get_doc(NEWS, private_article)
			article.rating_visibility = "Public"
			article.save()

	def test_search_respects_publication_window_with_and_without_morphology(self):
		global_settings = frappe.get_single("Global Search Settings")
		if NEWS not in {row.document_type for row in global_settings.allowed_in_global_search}:
			global_settings.append("allowed_in_global_search", {"document_type": NEWS})
			global_settings.save()
		start = self.stamp + timedelta(hours=1)
		end = start + timedelta(hours=1)
		article = self._article(published_on=start, publish_until=end)
		self._approve(article)
		# InnoDB FULLTEXT sees committed rows only. Simulate a candidate from a
		# stale index and exercise the real query policy and result projection.
		index_page = [[frappe._dict(doctype=NEWS, name=article)]]
		config = frappe._dict(language_profiles=[frappe._dict(language="ru", enabled=1)], providers=[])
		for moment, visible in ((start - timedelta(seconds=1), False), (start, True), (end, False)):
			for text, fuzzy in (("обслуживания", 0), ("обслуживанием", 1)):
				config.enabled = fuzzy
				with (
					self.subTest(moment=moment, query=text),
					self._at(moment),
					workflow_source_user(self.reader),
					patch.object(search_settings, "settings", return_value=config),
					patch.object(native_search, "_candidates", return_value=index_page),
					patch.object(
						frappe.local, "form_dict", frappe._dict(cmd=desk_search.METHOD), create=True
					),
				):
					run_search = frappe.get_attr(frappe.override_whitelisted_method(desk_search.METHOD))
					records = run_search(text, doctype=NEWS)
					self.assertEqual(article in {record["name"] for record in records}, visible)

	def _post_comment(self, article, user, content, **options):
		method = frappe.get_attr(frappe.override_whitelisted_method("frappe.desk.form.utils.add_comment"))
		with workflow_source_user(user):
			return method(NEWS, article, content, user, "News reader", **options).name

	def _discussion(self, article, user):
		method = frappe.get_attr(frappe.override_whitelisted_method("frappe.desk.form.load.getdoc"))
		with (
			workflow_source_user(user),
			patch.object(frappe.local, "response", frappe._dict(docs=[]), create=True),
		):
			method(NEWS, article)
			return frappe.response.docinfo

	def test_unsaved_discussion_is_empty_for_article_creators(self):
		method = frappe.get_attr(
			frappe.override_whitelisted_method(
				"frappe_comment_xt.overrides.whitelist.comment.get_all_replies"
			)
		)
		name = f"new-corporate-news-{self.token}"
		for user in ("Administrator", self.author):
			with self.subTest(user=user), workflow_source_user(user):
				self.assertEqual(method(NEWS, name), {})
		with workflow_source_user(self.reader), self.assertRaises(frappe.PermissionError):
			method(NEWS, name)

		other_author = self._user("other-author", AUTHOR)
		self.assertEqual(self._article(owner=other_author, set_name=name), name)
		with workflow_source_user(self.author), self.assertRaises(frappe.PermissionError):
			method(NEWS, name)

	def test_submitted_desk_actions_use_the_articles_category_permissions(self):
		article = self._article()
		self._approve(article)
		unrelated_owner = self._user("another-owner", CATEGORY_OWNER, READER)
		for user, can_cancel in (
			(self.reader, False),
			(self.author, False),
			(unrelated_owner, False),
			(self.category_owner, True),
			("Administrator", True),
		):
			with self.subTest(user=user), patch.object(frappe.local, "message_log", []) as messages:
				info = self._discussion(article, user)
				self.assertEqual(bool(info.permissions.get("cancel")), can_cancel)
				self.assertFalse(any(not message.get("message") for message in messages))

	def test_desk_report_metadata_is_available_to_a_category_owner(self):
		method = frappe.get_attr(frappe.override_whitelisted_method("frappe.desk.form.load.getdoc"))
		with (
			workflow_source_user(self.category_owner),
			patch.object(frappe.local, "response", frappe._dict(docs=[]), create=True),
		):
			self.assertFalse(frappe.get_doc("Report", "My Approvals").has_permission("read"))
			method("Report", "My Approvals")
			self.assertEqual(len(frappe.response.docs), 1)
			metadata = frappe.response.docs[0]
			self.assertEqual(metadata["report_name"], "My Approvals")
			self.assertEqual(metadata["ref_doctype"], "Workflow Task")
			self.assertNotIn("report_script", metadata)

	def test_discussion_excludes_editorial_log_and_enforces_the_article_window(self):
		end = self.stamp + timedelta(minutes=10)
		article = self._article(publish_until=end)
		self._approve(article)
		public = self._post_comment(article, self.reader, "График обновлён в справочнике подразделения.")
		frappe.get_doc(NEWS, article).add_comment("Workflow", "Служебные замечания редактора.")
		with self._at(self.stamp):
			response = self._discussion(article, self.another_reader)
			self.assertEqual([row.name for row in response.comments], [public])
			self.assertFalse(response.workflow_logs)
		with self._at(end):
			with self.assertRaises(frappe.PermissionError):
				self._discussion(article, self.another_reader)
			with self.assertRaises(frappe.PermissionError):
				self._post_comment(article, self.reader, "Эта публикация уже завершилась.")

	def test_discussion_respects_mention_audience_and_hidden_parent(self):
		article = self._article()
		self._approve(article)
		reader = self.reader
		recipient = self.another_reader
		frappe.db.set_value("User", recipient, "allowed_in_mentions", 1)
		public = self._post_comment(article, reader, "Уточнили порядок выдачи пропусков.")
		if not frappe.get_meta("Comment").has_field("custom_visibility"):
			self.assertEqual([row.name for row in self._discussion(article, recipient).comments], [public])
			return
		moderator = self._user("discussion-admin", READER, "System Manager")
		outside = self._user("mention-without-news")
		private = self._post_comment(
			article, reader, "Личная заметка.", custom_visibility="Visible to only you"
		)
		private_reply = self._post_comment(
			article,
			reader,
			"Продолжение заметки.",
			custom_visibility="Visible to everyone",
			custom_reply_to=private,
		)
		mention = self._post_comment(
			article,
			reader,
			f'<p><span class="mention" data-id="{recipient}">@Сотрудник</span> '
			f'<span class="mention" data-id="{outside}">@Коллега</span>, уточните график.</p>',
			custom_visibility="Visible to mentioned",
		)
		notice = {
			"document_type": NEWS,
			"document_name": article,
			"source_doctype": "Comment",
			"source_name": mention,
			"type": "Mention",
		}
		self.assertEqual(frappe.get_all("Notification Log", filters=notice, pluck="for_user"), [recipient])
		for viewer, roots in (
			(reader, {public, private, mention}),
			(recipient, {public, mention}),
			(moderator, {public}),
		):
			with self.subTest(viewer=viewer):
				self.assertEqual({row.name for row in self._discussion(article, viewer).comments}, roots)
		reply_method = frappe.get_attr(
			frappe.override_whitelisted_method(
				"frappe_comment_xt.overrides.whitelist.comment.get_all_replies"
			)
		)
		with workflow_source_user(reader):
			self.assertEqual([row.name for row in reply_method(NEWS, article)[private]], [private_reply])
		with workflow_source_user(moderator):
			self.assertNotIn(private, reply_method(NEWS, article))
			with self.assertRaises(frappe.PermissionError):
				client.get("Comment", private_reply)
		with self.assertRaises(frappe.PermissionError):
			self._post_comment(article, moderator, "Ответ вне аудитории.", custom_reply_to=private)
		another_article = self._article()
		self._approve(another_article)
		with self.assertRaises(frappe.PermissionError):
			self._post_comment(another_article, reader, "Ответ к другой статье.", custom_reply_to=public)

	def _notice_settings(self, audience):
		rule = frappe.get_doc(
			{
				"doctype": "Notification",
				"name": f"News fixture alert {self.token}",
				"subject": "{{ doc.headline }}",
				"notification_title": "{{ doc.headline }}",
				"notification_message": "Обновление на корпоративном портале",
				"document_type": NEWS,
				"event": "Custom",
				"channel": "System Notification",
				"notification_type": "Alert",
				"enabled": 1,
				"recipients": [{"receiver_by_role": audience}],
			}
		).insert()
		return frappe._dict(
			enabled=1,
			document_type=NEWS,
			headline_field="headline",
			urgency_field="priority",
			urgency_value="Urgent",
			starts_field="published_on",
			ends_field="urgent_until",
			publication_end_field="publish_until",
			audience_field="urgent_audience",
			company_field="company",
			notification=rule.name,
		)

	def test_announcement_is_queued_on_submit_and_delivered_once_in_its_window(self):
		audience = f"News emergency alerts {self.token}"
		frappe.get_doc({"doctype": "Role", "role_name": audience, "desk_access": 1}).insert()
		target = self._user("bell-recipient", READER, audience)
		removed = self._user("bell-removed", READER, audience)
		self._restrict_company(target, self.company)
		self._restrict_company(removed, self.company)
		start = self.stamp + timedelta(hours=1)
		urgent_end = start + timedelta(hours=1)
		with (
			patch.object(announcements, "settings", return_value=self._notice_settings(audience)),
			self._at(self.stamp),
		):
			ordinary = self._article()
			self._approve(ordinary)
			self.assertFalse(
				frappe.db.exists(delivery.QUEUE, {"document_type": NEWS, "document_name": ordinary})
			)
			article = self._article(
				priority="Urgent",
				published_on=start,
				urgent_until=urgent_end,
				urgent_audience=audience,
				background_color="#293B53",
			)
			queue_filter = {"document_type": NEWS, "document_name": article}
			bell_filter = {"document_type": NEWS, "document_name": article, "type": "Alert"}
			self.assertFalse(frappe.db.exists(delivery.QUEUE, queue_filter))
			self._approve(article)
			job = frappe.db.get_value(
				delivery.QUEUE, queue_filter, ["name", "status", "due_at"], as_dict=True
			)
			self.assertEqual((job.status, job.due_at), ("Pending", start))
			delivery.deliver(job.name)
			self.assertEqual(frappe.db.count("Notification Log", bell_filter), 0)
			frappe.db.set_value("User", removed, "enabled", 0)
			frappe.clear_cache(user=removed)
			with self._at(start):
				with workflow_source_user(target):
					notice = announcements.current()
					self.assertEqual(notice["route"].rsplit("/", 1)[-1], article)
					self.assertEqual(notice["background_color"], "#293B53")
					fields = announcements.readable_fields(NEWS) - {"background_color"}
					with patch.object(announcements, "readable_fields", return_value=fields):
						self.assertNotIn("background_color", announcements.current())
				with workflow_source_user(self.another_reader):
					self.assertIsNone(announcements.current())
				# Exercise a rollback and retry without committing the synthetic records.
				notification_log = type(frappe.new_doc("Notification Log"))
				rollback = frappe.db.rollback
				frappe.db.savepoint("news_alert_attempt")
				with (
					patch.object(
						notification_log,
						"before_insert",
						side_effect=RuntimeError("Delivery fixture failure"),
					),
					patch.object(
						frappe.db, "rollback", side_effect=lambda: rollback(save_point="news_alert_attempt")
					),
				):
					delivery.deliver(job.name)
				retry = frappe.db.get_value(
					delivery.QUEUE, job.name, ["status", "attempts", "due_at"], as_dict=True
				)
				self.assertEqual((retry.status, retry.attempts), ("Failed", 1))
				self.assertEqual(frappe.db.count("Notification Log", bell_filter), 0)
				self.assertFalse(frappe.db.exists(delivery.QUEUE, {**queue_filter, "recipient": target}))
			with self._at(retry.due_at):
				delivery.deliver(job.name)
				delivery.deliver(job.name)
				self.assertEqual(
					frappe.get_all("Notification Log", filters=bell_filter, pluck="for_user"), [target]
				)
			with self._at(urgent_end), workflow_source_user(target):
				self.assertIsNone(announcements.current())
				self.assertTrue(frappe.get_doc(NEWS, article).has_permission("read"))
