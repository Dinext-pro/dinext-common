from unittest import TestCase

from dinext_common.desk_search.language import SearchQuery, excerpt


class TestPortalLanguage(TestCase):
	def test_inflections_and_yo_match_without_a_synonym(self):
		self.assertEqual(SearchQuery("Соловьёвой").score("Соловьева Марина"), 20)
		self.assertEqual(SearchQuery("продлением договоров").score("Порядок продления договора"), 20)
		self.assertEqual(SearchQuery("сотрудниками").score("Сотрудники казначейства"), 20)

	def test_exact_title_precedes_inflected_body(self):
		query = SearchQuery("договор")
		self.assertGreater(query.score("Договор"), query.score("Порядок", "Сведения о договорах"))
		self.assertEqual(SearchQuery("отпускные").score("Порядок предоставления отпусков"), 0)

	def test_quoted_phrase_and_registration_number_are_literal(self):
		self.assertEqual(SearchQuery('"продление договора"').score("Продлением договора"), 0)
		self.assertEqual(SearchQuery('"продление договора"').score("Продление договора"), 40)
		self.assertEqual(SearchQuery("ЮУ-014/26").score("ЮУ-014/26 Соглашение"), 40)
		self.assertEqual(SearchQuery("ЮУ-014/26").score("ЮУ-014/260 Соглашение"), 0)

	def test_excerpt_contains_original_form(self):
		body = "Порядок использования. " * 25 + "Сотрудниками подтверждены результаты."
		self.assertIn("Сотрудниками", excerpt(body, SearchQuery("сотрудник"), maximum=120))
