import re

import frappe
from frappe import _
from frappe.model.document import Document

from dinext_common.infosec import privacy_sources as sources
from dinext_common.infosec.privacy_consent import require_manager


class PersonalDataSource(Document):
	def validate(self):
		require_manager()
		if not re.fullmatch(r"PDS-[0-9]{5,16}", self.name or ""):
			raise frappe.ValidationError(_("Use the generated personal data source identifier."))
		if self.enabled:
			sources.validate_source(self)

	def on_update(self):
		from dinext_common.infosec.privacy_events import record_configuration
		record_configuration(self, method="on_update")

	def on_trash(self):
		from dinext_common.infosec.privacy_events import record_configuration
		require_manager()
		record_configuration(self, method="on_trash")

	def before_rename(self, old, new, merge=False):
		raise frappe.ValidationError(_("Edit the source title to rename a personal data source."))


@frappe.whitelist()
def field_choices(source_doctype: str, intermediate_doctype: str | None = None):
	require_manager()
	meta = frappe.get_meta(source_doctype)
	links = [df for df in meta.fields if df.fieldtype == "Link" and not df.get("is_virtual")]
	return {
		"fields": [df.fieldname for df in meta.fields if sources.selectable(df)],
		"direct": [df.fieldname for df in links if df.options == "User"],
		"through": [df.fieldname for df in links if df.options == intermediate_doctype],
		"users": [df.fieldname for df in frappe.get_meta(intermediate_doctype).fields
			if df.fieldtype == "Link" and not df.get("is_virtual") and df.options == "User"] if intermediate_doctype else [],
	}


@frappe.whitelist()
def check_configuration(name: str):
	require_manager()
	doc = frappe.get_doc(sources.SOURCE, name)
	doc.check_permission("read")
	try:
		sources.validate_source(doc)
	except frappe.ValidationError:
		return False
	return True
