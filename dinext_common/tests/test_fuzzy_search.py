from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from dinext_common.dinext_common.doctype.fuzzy_search_settings.fuzzy_search_settings import FuzzySearchSettings
from dinext_common.portal import announcements, delivery, search, search_settings
from dinext_common.portal.language import SearchQuery, mode


class TestFuzzySearch(TestCase):
	def test_language_selection(self):
		self.assertEqual(mode("ru-RU"), "Dictionary")
		self.assertEqual(mode("en"), "Stemming")
		self.assertEqual(mode("ja"), "Standard")
		self.assertTrue(SearchQuery("договорами contracts", ("ru", "en")).score("договор contract"))
		self.assertFalse(SearchQuery("договорами contracts", ("ru",)).score("договор contract"))
		self.assertTrue(SearchQuery("payments", ("de", "en")).score("payment"))
		self.assertFalse(SearchQuery('"contracts"', ("en",)).score("contract"))

	def test_legacy_text_provider_uses_the_russian_profile_and_site_switch(self):
		config = frappe._dict(
			enabled=1,
			language_profiles=[frappe._dict(language="ru", enabled=1)],
			providers=[
				frappe._dict(provider_id="files.text_search", enabled=1),
				frappe._dict(provider_id="files.semantic_search", enabled=1),
			],
		)
		with patch.object(search_settings, "registry", return_value={
			"files.text_search": {},
			"files.semantic_search": {"confirmed": True},
		}):
			self.assertEqual(search_settings.language(config), "ru")
			self.assertEqual(
				search_settings.lines(FuzzySearchSettings.enabled_providers.fget(config)),
				["files.text_search"],
			)
		config.language_profiles.append(frappe._dict(language="en", enabled=1))
		self.assertEqual(search_settings.language(config), ("en", "ru"))

	def test_only_registered_and_enabled_providers_run_once_for_submit(self):
		config = frappe._dict(
			enabled=1, language_profiles=[], related_terms=[frappe._dict(query="cats", related_query="pets")]
		)
		methods = {"text": {}, "vector": {"confirmed": True}}
		with (
			patch.object(search_settings, "settings", return_value=config),
			patch.object(search_settings, "registry", return_value=methods),
			patch.object(search, "can_search", return_value=True),
			patch.object(frappe, "get_attr") as get,
		):
			get.return_value.return_value = []
			for text in (False, True):
				for vector in (False, True):
					config.providers = [
						frappe._dict(provider_id=n, enabled=v)
						for n, v in (("text", text), ("vector", vector), ("unregistered", True))
					]
					get.reset_mock()
					search.search("cats")
					self.assertEqual(get.return_value.call_count, 2 if text else 0)
					get.reset_mock()
					for literal in ('"cats"', "ABC-012", "#abc", "id:XYZ"):
						search.search(literal, confirmed=True)
					get.assert_not_called()
					search.search("cats", confirmed=True)
					self.assertEqual(get.return_value.call_count, int(vector))
					if vector:
						get.assert_called_once_with("vector")
						self.assertEqual(get.return_value.call_args.args[0].text, "cats")


class TestAnnouncementQueue(TestCase):
	def setUp(self):
		self.now = datetime(2026, 12, 15, 12)
		self.config = frappe._dict(
			notification="Bulletin",
			starts_field="start",
			publication_end_field="end",
			ends_field="urgent_end",
			urgency_field="priority",
			urgency_value="Urgent",
		)
		self.doc = frappe._dict(
			doctype="Note",
			name="NEWS-1",
			priority="Urgent",
			creation=self.now,
			start=self.now + timedelta(hours=1),
			end=self.now + timedelta(hours=3),
			urgent_end=self.now + timedelta(hours=2),
			meta=Mock(),
			get_doc_before_save=Mock(return_value=None),
		)
		self.doc.meta.get_field.return_value.fieldtype = "Datetime"
		self.db = self.enterContext(patch.object(frappe, "db", new=Mock()))
		self.db.get_value.return_value = None
		self.enterContext(patch.object(delivery, "now_datetime", return_value=self.now))

	def test_reschedule_and_cancel_before_due(self):
		with patch.object(delivery, "_record") as record, patch.object(frappe, "enqueue") as enqueue:
			delivery.schedule(self.config, self.doc, "on_update")
			record.assert_called_once()
			self.assertEqual(record.call_args.args[-1], self.doc.start)
			self.db.get_value.return_value = frappe._dict(name="job", status="Pending")
			self.doc.start += timedelta(minutes=5)
			delivery.schedule(self.config, self.doc, "on_update")
			self.assertEqual(self.db.set_value.call_args.args[-1]["due_at"], self.doc.start)
			self.doc.priority = "Normal"
			delivery.schedule(self.config, self.doc, "on_update")
			self.db.set_value.assert_called_with(delivery.QUEUE, "job", "status", "Cancelled")
			enqueue.assert_not_called()

	def test_earlier_expiration_wins_and_archive_edits_do_not_alert(self):
		self.assertEqual(announcements.expiry(self.config, self.doc), self.doc.urgent_end)
		self.doc.end = self.doc.urgent_end - timedelta(minutes=5)
		self.assertEqual(announcements.expiry(self.config, self.doc), self.doc.end)
		self.assertFalse(delivery._eligible(self.config, self.doc, self.doc.end))
		self.doc.start = self.now - timedelta(hours=2)
		self.doc.get_doc_before_save.return_value = self.doc
		with patch.object(delivery, "_record") as record:
			delivery.schedule(self.config, self.doc, "on_update")
			record.assert_not_called()

	def test_failure_rolls_back_alert_and_schedules_retry(self):
		self.db.get_value.return_value = frappe._dict(attempts=0, status="Pending", due_at=self.now)
		with patch.object(delivery, "_process", side_effect=RuntimeError), patch.object(frappe, "logger"):
			delivery.deliver("job")
		self.db.rollback.assert_called_once()
		self.db.set_value.assert_called_once_with(
			delivery.QUEUE,
			"job",
			{"status": "Failed", "attempts": 1, "due_at": self.now + timedelta(minutes=1)},
		)
