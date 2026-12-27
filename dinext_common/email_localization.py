"""Recipient language and per-string fallback for automatic email."""

from contextlib import contextmanager
from functools import partial

import frappe
from frappe.translate import get_all_translations, get_parent_language, print_language


def email_languages(recipient):
	"""Return lookup languages in order, independent of the logged-in user."""
	preferred = None
	if isinstance(recipient, str) and recipient:
		preferred = frappe.db.get_value("User", recipient, "language")
		if preferred is None and "@" in recipient:
			preferred = frappe.db.get_value("User", {"email": recipient}, "language")
	site_language = frappe.db.get_single_value("System Settings", "language")

	languages = []
	for language in dict.fromkeys((preferred, site_language, "en")):
		if language:
			languages.append(language)
			if language == "en" or get_parent_language(language) == "en":
				break
	return tuple(languages)


def _translate(languages, msg, context=None):
	key = frappe.as_unicode(msg).strip()
	if not key:
		return msg
	for language in languages:
		catalog = get_all_translations(language)
		if context and (translated := catalog.get(f"{key}:{context}")):
			return translated
		if translated := catalog.get(key):
			return translated
	return msg


def email_translator(recipient=None):
	"""Bind translation once for multiple strings in one render."""
	scope = getattr(frappe.local, "dinext_email_translation", None)
	if scope and (recipient is None or recipient == scope[0]):
		return scope[1]
	return partial(_translate, email_languages(recipient))


def dinext_email_translate(source, recipient=None, context=None):
	"""Translate a shipped string in a regular Jinja Email Template."""
	return email_translator(recipient)(source, context=context)


def jinja_email_translator(translate):
	"""Keep the native Jinja translation signature for administrator templates."""
	def translate_message(msg, lang=None, context=None):
		if lang:
			return frappe._(msg, lang=lang, context=context)
		return translate(msg, context=context)

	return translate_message


@contextmanager
def email_language(recipient):
	"""Use the recipient's language for native rendering and the mail footer."""
	languages = email_languages(recipient)
	translator = partial(_translate, languages)
	keys = ("lang", "jenv_restricted", "jenv_unrestricted", "dinext_email_translation")
	previous = {key: getattr(frappe.local, key, None) for key in keys}
	try:
		with print_language(languages[0]):
			frappe.local.dinext_email_translation = (recipient, translator)
			yield translator
	finally:
		# Some Frappe versions do not restore the print context on a render error.
		for key, value in previous.items():
			setattr(frappe.local, key, value)

