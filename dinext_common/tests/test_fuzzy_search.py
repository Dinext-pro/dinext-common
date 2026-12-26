from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from dinext_common.dinext_common.doctype.fuzzy_search_settings.fuzzy_search_settings import FuzzySearchSettings
from dinext_common.desk_search import search, search_settings
from dinext_common.desk_search.language import SearchQuery, mode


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
