"""Seed the stock getting-started article during the first installation."""

from pathlib import Path

import frappe
from frappe.utils import now_datetime
from frappe.utils.file_manager import save_file

from dinext_common.portal import news, news_setup, publication_catalog
from dinext_common.workflow_approval.scenarios.compat import authorized_finalization

RECORD_NAME = "dinext-getting-started"
CATEGORY_TITLE = "Getting Started with Dinext"
COVER_FILENAME = "dinext-getting-started.jpg"


def _create_draft():
	directory = Path(frappe.get_app_path("dinext_common", "portal", "welcome_content"))
	language = (frappe.get_system_settings("language") or "en").replace("_", "-").split("-", 1)[0]
	content = frappe.get_file_json(str(directory / ("ru.json" if language.lower() == "ru" else "en.json")))
	cover = (directory / COVER_FILENAME).read_bytes()

	if not frappe.db.exists(news.CATEGORY, RECORD_NAME):
		frappe.get_doc({
			"doctype": news.CATEGORY,
			"category_title": CATEGORY_TITLE,
			"category_owner": "Administrator",
		}).insert(set_name=RECORD_NAME)

	article = frappe.get_doc({
		"doctype": news.ARTICLE,
		"headline": content["headline"],
		"subtitle": content["subtitle"],
		"article": "\n".join(content["body"]),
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
