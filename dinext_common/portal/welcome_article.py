"""Seed the stock getting-started article during the first installation."""

from pathlib import Path

import frappe
from frappe.utils import get_datetime, get_datetime_in_timezone, now_datetime
from frappe.utils.file_manager import save_file
from frappe.utils.global_search import update_global_search

from dinext_common.portal import news, news_setup, publication_catalog
from dinext_common.workflow_approval.scenarios.compat import authorized_finalization

RECORD_NAME = "dinext-getting-started"
CATEGORY_TITLE = "Getting Started with Dinext"
COVER_FILENAME = "dinext-getting-started.jpg"
CONTENT_DIRECTORY = Path(__file__).with_name("welcome_content")
SETUP_REVISION_KEY = "dinext_welcome_article_setup_revision"


def _localized_content(language):
	language = (language or "en").replace("_", "-").split("-", 1)[0]
	filename = "ru.json" if language.lower() == "ru" else "en.json"
	content = frappe.get_file_json(str(CONTENT_DIRECTORY / filename))
	return {
		"headline": content["headline"],
		"subtitle": content["subtitle"],
		"article": "\n".join(content["body"]),
	}


def _create_draft():
	content = _localized_content(frappe.get_system_settings("language"))
	cover = (CONTENT_DIRECTORY / COVER_FILENAME).read_bytes()

	if not frappe.db.exists(news.CATEGORY, RECORD_NAME):
		frappe.get_doc({
			"doctype": news.CATEGORY,
			"category_title": CATEGORY_TITLE,
			"category_owner": "Administrator",
		}).insert(set_name=RECORD_NAME)

	article = frappe.get_doc({
		"doctype": news.ARTICLE,
		**content,
		"topic": RECORD_NAME,
		"publication_kind": frappe.db.get_value(publication_catalog.KIND, {
			"kind_name": "Instruction", "disabled": 0,
		}),
		"published_on": now_datetime(),
	}).insert(set_name=RECORD_NAME)
	file = save_file(COVER_FILENAME, cover, news.ARTICLE, article.name, is_private=1, df="cover_image")
	article.cover_image = file.file_url
	return article.save()


def install() -> None:
	if frappe.flags.in_install != "dinext_common":
		raise frappe.PermissionError
	if frappe.db.exists(news.ARTICLE, RECORD_NAME):
		return

	# The editorial workflow is installed after fixture sync. Submit only this stock publication.
	article = _create_draft()
	news_setup._ensure_record("Workflow State", "workflow_state_name", news_setup.APPROVED)
	article.set(news_setup.STATE_FIELD, news_setup.APPROVED)
	with authorized_finalization(article):
		article.submit()
	if not frappe.is_setup_complete():
		frappe.db.set_default(SETUP_REVISION_KEY, article.modified)


def complete_setup(args=None):
	"""Finalize an untouched stock article after the wizard sets the language and time zone."""
	revision = frappe.db.get_value(
		"DefaultValue", {"parent": "__default", "defkey": SETUP_REVISION_KEY}, "defvalue", for_update=True
	)
	if not revision:
		return

	try:
		article = frappe.get_doc(news.ARTICLE, RECORD_NAME, for_update=True)
	except frappe.DoesNotExistError:
		article = None
	if article and article.docstatus == 1 and get_datetime(article.modified) == get_datetime(revision):
		settings = frappe.get_single("System Settings")
		published_on = get_datetime_in_timezone(settings.time_zone).replace(tzinfo=None)
		article.db_set({**_localized_content(settings.language), "published_on": published_on})
		update_global_search(article)
	frappe.db.set_default(SETUP_REVISION_KEY, None)
