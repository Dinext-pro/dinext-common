"""Publish the Website Theme compiled by Frappe after correcting its legacy Inter import."""

import os
import re
from contextlib import ExitStack
from functools import partial
from html import escape
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

import frappe
from frappe import _
from frappe.website.doctype.website_theme import website_theme
from tinycss2 import parse_stylesheet

_THEME_URL = "/files/website_theme/"
_LEGACY_INTER_CSS = "frappe/public/css/fonts/inter/inter.css"
_INTER_CSS = "/assets/frappe/css/fonts/inter/inter.css"


class DinextWebsiteTheme(website_theme.WebsiteTheme):
	def generate_bootstrap_theme(self):
		folder = _theme_folder()
		suffix = frappe.generate_hash(length=8) if self.custom else "style"
		filename = f"{frappe.scrub(self.name)}_{suffix}.css"
		output = folder / filename
		if any(separator in filename for separator in (os.sep, os.altsep) if separator) or not (
			output.resolve().is_relative_to(folder)
		):
			frappe.throw(
				_("Theme name cannot contain '/' or path separators"), title=_("Invalid Website Theme Name")
			)

		folder.mkdir(parents=True, exist_ok=True)
		scss = website_theme.get_scss(self)
		# Staging inside the destination keeps publication atomic when public/files is a symlink.
		with ExitStack() as staging:
			stage = staging.enter_context(TemporaryDirectory(dir=folder, prefix=".theme-"))
			staged = Path(stage) / filename
			result = run(
				["node", "generate_bootstrap_theme.js", str(staged), scss.replace("\n", "\\n")],
				cwd=frappe.get_app_source_path("frappe"),
				capture_output=True,
				check=False,
			)
			# The v15 compiler prints the path after writing CSS and can report errors with exit status 0.
			finished = result.stdout.endswith(os.fsencode(staged) + b"\n")
			if result.stderr or result.returncode or not finished or not staged.is_file():
				details = escape(frappe.safe_decode(result.stderr)).replace("\n", "<br>")
				frappe.throw(
					f'<div style="font-family: monospace;">{details}</div>'
					if details
					else _("Website theme compilation failed.")
				)
			css = staged.read_bytes()
			corrected = _fix_inter_import(css)
			if corrected != css:
				staged.write_bytes(corrected)
			# The public stylesheet must be readable by the web server.
			staged.chmod(0o644)
			if self.custom:
				staged.replace(output)
				frappe.db.after_rollback.add(partial(output.unlink, missing_ok=True))
			else:
				# The standard URL is live already. Keep serving its last committed stylesheet.
				cleanup = staging.pop_all().close
				frappe.db.after_rollback.add(cleanup)
				frappe.db.after_commit.add(partial(_publish_standard_theme, staged, output, cleanup))
		self.theme_scss = scss
		self.theme_url = _THEME_URL + filename
		frappe.msgprint(_("Compiled Successfully"), alert=True)

	def on_update(self):
		super().on_update()
		if not self.custom or not (previous := self.get_doc_before_save()):
			return

		# Frappe gives custom themes a fresh URL. Keep the old URL valid until the save commits.
		prefix = _THEME_URL + frappe.scrub(self.name) + "_"
		previous_url = previous.theme_url or ""
		if previous_url != self.theme_url and re.fullmatch(
			re.escape(prefix) + r"(?:[a-f0-9]{8}|style)\.css", previous_url
		):
			previous_file = _theme_folder() / previous_url.removeprefix(_THEME_URL)
			frappe.db.after_commit.add(partial(previous_file.unlink, missing_ok=True))


def _publish_standard_theme(staged, output, cleanup):
	try:
		staged.replace(output)
	finally:
		cleanup()


def _theme_folder():
	return Path(frappe.utils.get_files_path("website_theme", is_private=False)).resolve()


def _fix_inter_import(css):
	if _LEGACY_INTER_CSS.encode() not in css:
		return css

	text = css.decode("utf-8")
	source = text.removeprefix("\ufeff")
	for rule in parse_stylesheet(source, skip_comments=True, skip_whitespace=True):
		if rule.type != "at-rule" or rule.lower_at_keyword != "import":
			continue
		url = next((token for token in rule.prelude if token.type not in ("whitespace", "comment")), None)
		if url is None or url.type != "string" or url.value != _LEGACY_INTER_CSS:
			continue

		# Change only the URL token so every other byte of the compiled CSS stays intact.
		line_starts = [0, *(match.end() for match in re.finditer("\n", source))]
		start = line_starts[url.source_line - 1] + url.source_column + len(text) - len(source)
		end = start + len(_LEGACY_INTER_CSS)
		if text[start:end] == _LEGACY_INTER_CSS:
			return (text[:start] + _INTER_CSS + text[end:]).encode("utf-8")
	return css
