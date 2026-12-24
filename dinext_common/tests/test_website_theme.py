import tempfile
import unittest
from contextlib import ExitStack
from functools import partial
from importlib import import_module
from pathlib import Path
from stat import S_IMODE
from subprocess import CompletedProcess, run
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import CallbackManager
from frappe.website.doctype.website_theme import website_theme

from dinext_common.hooks import override_doctype_class


class TestWebsiteThemeCompilation(unittest.TestCase):
	def setUp(self):
		stack = ExitStack()
		self.addCleanup(stack.close)
		self.files = Path(stack.enter_context(tempfile.TemporaryDirectory()))
		self.folder = self.files / "website_theme"
		stack.enter_context(patch("frappe.translate.get_all_translations", return_value={}))
		stack.enter_context(patch("frappe.utils.get_files_path", return_value=str(self.folder)))
		self.callbacks = SimpleNamespace(after_commit=CallbackManager(), after_rollback=CallbackManager())
		missing = object()
		for attribute, value in (
			("flags", frappe._dict(mute_messages=True)),
			("db", self.callbacks),
		):
			previous = getattr(frappe.local, attribute, missing)
			if previous is missing:
				stack.callback(delattr, frappe.local, attribute)
			else:
				stack.callback(setattr, frappe.local, attribute, previous)
			setattr(frappe.local, attribute, value)

	def make_theme(self, name="Example Theme", custom=False):
		controller = website_theme.WebsiteTheme
		if override := override_doctype_class.get("Website Theme"):
			module, attr = override.rsplit(".", 1)
			controller = getattr(import_module(module), attr)
		theme = controller.__new__(controller)
		theme.name = name
		theme.custom = custom
		theme.theme_url = None
		return theme

	def compile(self, theme, scss, *, commit=True):
		with patch.object(website_theme, "get_scss", return_value=scss):
			theme.generate_bootstrap_theme()
		if commit:
			self.commit()

	def commit(self):
		self.callbacks.after_rollback.reset()
		self.callbacks.after_commit.run()

	def rollback(self):
		self.callbacks.after_commit.reset()
		self.callbacks.after_rollback.run()

	def published_css(self, theme):
		return self.folder / Path(theme.theme_url).name

	def test_rewrites_the_legacy_inter_import_and_keeps_other_css(self):
		scss = (
			'@import url("https://fonts.example.test/css2?family=Other:wght@300;400");\n'
			'@import "frappe/public/css/fonts/inter/inter.css";\n'
			'@import "relative.css";\n'
			'.example::after { content: \'@import"frappe/public/css/fonts/inter/inter.css"; Ё\'; }'
		)
		theme = self.make_theme()
		self.compile(theme, scss)
		css = self.published_css(theme).read_text()
		self.assertIn('@import"/assets/frappe/css/fonts/inter/inter.css";', css)
		self.assertIn('@import"https://fonts.example.test/css2?family=Other:wght@300;400";', css)
		self.assertIn('@import"relative.css";', css)
		self.assertIn('frappe/public/css/fonts/inter/inter.css"; Ё', css)
		self.assertEqual(theme.theme_scss, scss)
		self.assertEqual(theme.theme_url, "/files/website_theme/example_theme_style.css")

	def test_publishes_web_readable_css_under_a_restrictive_umask(self):
		with patch("dinext_common.overrides.website_theme.run", partial(run, umask=0o077)):
			for custom in (False, True):
				with self.subTest(custom=custom):
					theme = self.make_theme(custom=custom)
					self.compile(theme, ".example { color: red; }")
					self.assertEqual(S_IMODE(self.published_css(theme).stat().st_mode), 0o644)

	def test_replaces_a_standard_theme_at_the_same_url_after_commit(self):
		theme = self.make_theme()
		self.compile(theme, ".example { color: red; }")
		url = theme.theme_url
		self.compile(theme, ".example { color: blue; }", commit=False)
		self.assertEqual(theme.theme_url, url)
		self.assertEqual(self.published_css(theme).read_text(), ".example{color:red}")

		self.commit()

		self.assertEqual(self.published_css(theme).read_text(), ".example{color:blue}")
		self.assertEqual(list(self.folder.iterdir()), [self.published_css(theme)])

	def test_a_standard_theme_rollback_keeps_the_working_css(self):
		theme = self.make_theme()
		self.compile(theme, ".example { color: red; }")
		self.compile(theme, ".example { color: blue; }", commit=False)

		self.rollback()

		self.assertEqual(self.published_css(theme).read_text(), ".example{color:red}")
		self.assertEqual(list(self.folder.iterdir()), [self.published_css(theme)])

	def test_a_failed_rebuild_keeps_working_custom_css(self):
		theme = self.make_theme(custom=True)
		self.compile(theme, ".example { color: red; }")
		old_url = theme.theme_url
		old_output = self.published_css(theme)

		with self.assertRaises(frappe.ValidationError):
			self.compile(theme, ".example { color: }")

		self.assertEqual(theme.theme_url, old_url)
		self.assertTrue(old_output.is_file(), "The current URL must still point to a CSS file")
		self.assertEqual(old_output.read_text(), ".example{color:red}")
		self.assertEqual(list(self.folder.iterdir()), [old_output])

	def test_an_incomplete_compiler_output_does_not_replace_the_working_css(self):
		theme = self.make_theme()
		self.compile(theme, ".example { color: red; }")

		def incomplete_compiler(command, **kwargs):
			Path(command[2]).write_bytes(b"")
			return CompletedProcess(command, 0, stdout=b"", stderr=b"")

		with patch("dinext_common.overrides.website_theme.run", side_effect=incomplete_compiler):
			with self.assertRaises(frappe.ValidationError):
				self.compile(theme, ".example { color: blue; }")

		self.assertEqual(self.published_css(theme).read_text(), ".example{color:red}")

	def test_accepts_a_successful_empty_stylesheet(self):
		theme = self.make_theme(custom=True)
		self.compile(theme, ":root {}")
		self.assertEqual(self.published_css(theme).read_bytes(), b"")

	def test_custom_theme_keeps_previous_url_until_commit(self):
		theme = self.make_theme(custom=True)
		self.compile(theme, ".example { color: red; }")
		old_output = self.published_css(theme)
		theme._doc_before_save = SimpleNamespace(theme_url=theme.theme_url)
		other_theme = self.folder / "example_theme_other_style.css"
		other_theme.write_text(".other{}")

		self.compile(theme, ".example { color: blue; }", commit=False)
		with patch.object(website_theme.WebsiteTheme, "clear_cache_if_current_theme"):
			theme.on_update()

		new_output = self.published_css(theme)
		self.assertRegex(new_output.name, r"^example_theme_[0-9a-f]{8}\.css$")
		self.assertNotEqual(new_output, old_output)
		self.assertTrue(old_output.is_file())
		self.assertEqual(new_output.read_text(), ".example{color:blue}")
		self.commit()
		self.assertFalse(old_output.exists())
		self.assertTrue(new_output.is_file())
		self.assertTrue(other_theme.is_file())

	def test_a_custom_theme_rollback_discards_the_unused_revision(self):
		theme = self.make_theme(custom=True)
		self.compile(theme, ".example { color: red; }")
		old_output = self.published_css(theme)
		theme._doc_before_save = SimpleNamespace(theme_url=theme.theme_url)

		self.compile(theme, ".example { color: blue; }", commit=False)
		new_output = self.published_css(theme)
		self.rollback()
		self.assertFalse(new_output.exists())
		self.assertEqual(old_output.read_text(), ".example{color:red}")
