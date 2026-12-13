"""Source configuration shared by the Desk header, report and index jobs."""

import frappe
from frappe import _
from frappe.utils import cstr, now_datetime

from dinext_common.portal.access import DATE_FIELDS, FILTER_FIELDS, TEXT_FIELDS, validate_field, validate_source

SETTINGS = "Portal Search Settings"
REPORT = "Portal Search"


def settings():
	if not frappe.db.exists("DocType", SETTINGS, cache=True):
		return None
	return frappe.get_cached_doc(SETTINGS)


def lines(value):
	return list(dict.fromkeys(line.strip() for line in cstr(value).splitlines() if line.strip()))


def providers():
	return frappe.get_hooks("portal_search_providers") or []


def language(settings_doc):
	return settings_doc.language or "ru"


def validate(doc):
	sources = set()
	for source in doc.sources:
		if source.document_type in sources:
			frappe.throw(_("Each portal search source can be configured once."))
		sources.add(source.document_type)
		meta = validate_source(source.document_type)
		validate_field(meta, source.title_field, TEXT_FIELDS, required=True)
		for field in lines(source.index_fields):
			validate_field(meta, field, TEXT_FIELDS)
		validate_field(meta, source.publication_field, FILTER_FIELDS)
		validate_field(meta, source.date_field, DATE_FIELDS)
		validate_field(meta, source.published_from_field, DATE_FIELDS)
		if bool(source.publication_field) != bool(source.publication_value):
			frappe.throw(_("Set both the publication field and its value."))
	if set(lines(doc.enabled_providers)) - set(providers()):
		frappe.throw(_("Select a registered portal search provider."))


def publication_filters(source, *, for_index=False):
	filters = {source.publication_field: source.publication_value} if source.publication_field else {}
	if source.published_from_field and not for_index:
		filters[source.published_from_field] = ["<=", now_datetime()]
	return filters


def on_source_change(doc, method=None, *args, **kwargs):
	if frappe.flags.in_install or frappe.flags.in_migrate:
		return
	config = settings()
	if config and config.enabled and any(row.document_type == doc.doctype for row in config.sources):
		old_name = args[0] if method == "after_rename" and args else None
		frappe.enqueue(
			"dinext_common.portal.index.update_record",
			queue="short",
			enqueue_after_commit=True,
			doctype=doc.doctype,
			name=doc.name,
			old_name=old_name,
		)


def queue_rebuild():
	frappe.enqueue("dinext_common.portal.index.rebuild", queue="long", enqueue_after_commit=True)


@frappe.whitelist(methods=["POST"])
def rebuild_index():
	frappe.only_for("System Manager")
	queue_rebuild()

def share_report_metadata():
	"""Allow Desk to load the report definition without exposing other reports."""
	from frappe.share import add_docshare

	share = {"share_doctype": "Report", "share_name": REPORT, "everyone": 1, "read": 1}
	if frappe.db.exists("Report", REPORT) and not frappe.db.exists("DocShare", share):
		add_docshare("Report", REPORT, everyone=1, flags={"ignore_share_permission": True})
