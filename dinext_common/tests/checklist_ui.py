"""Isolated checklist records for browser acceptance on the configured test site."""

import re

import frappe

from dinext_common.checklists import api
from dinext_common.checklists.schema import LISTS, SETTINGS, TEMPLATE


def seed():
	frappe.set_user("Administrator")
	tag = frappe.generate_hash(length=12)
	doctype = "Checklist QA " + tag
	frappe.get_doc({
		"doctype": "DocType",
		"name": doctype,
		"custom": 1,
		"module": "Dinext Common",
		"is_submittable": 1,
		"allow_rename": 1,
		"fields": [
			{"fieldname": "details_tab", "label": "Details", "fieldtype": "Tab Break"},
			{"fieldname": "subject", "label": "Subject", "fieldtype": "Data", "reqd": 1},
			{"fieldname": "workflow_tab", "label": "Workflow", "fieldtype": "Tab Break"},
			{"fieldname": "stage", "label": "Stage", "fieldtype": "Select", "options": "Open\nWorking", "default": "Open"},
			{"fieldname": "reference_user", "label": "Reference User", "fieldtype": "Link", "options": "User"},
		],
		"permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1, "submit": 1, "cancel": 1}],
	}).insert()
	settings = frappe.get_single(SETTINGS)
	settings.append("enabled_doctypes", {"reference_doctype": doctype})
	settings.save()
	frappe.clear_cache(doctype=doctype)

	layout = frappe.get_doc({
		"doctype": "DocType Layout",
		"name": doctype + " Plain",
		"route": doctype.lower().replace(" ", "-") + "-plain",
		"document_type": doctype,
		"fields": [
			{"fieldname": "subject", "label": "Subject"},
			{"fieldname": "stage", "label": "Stage"},
		],
	}).insert()
	template = frappe.get_doc({
		"doctype": TEMPLATE,
		"template_name": "Checklist QA " + tag,
		"reference_doctypes": [{"reference_doctype": doctype}],
		"items": [{"subject": "Collect files"}, {"subject": "Sign acceptance"}],
	}).insert()

	first = frappe.get_doc({"doctype": doctype, "subject": "Checklist QA first"}).insert()
	second = frappe.get_doc({"doctype": doctype, "subject": "Checklist QA second"}).insert()
	sample = frappe.get_doc({"doctype": doctype, "subject": "Checklist QA sample"}).insert()
	cancelled = frappe.get_doc({"doctype": doctype, "subject": "Checklist QA cancelled"}).insert()
	add_sample(doctype, cancelled.name)
	cancelled.reload().submit().cancel()
	frappe.clear_cache(user=frappe.session.user)
	return {
		"doctype": doctype, "first": first.name, "second": second.name, "sample": sample.name,
		"template": template.name, "layout": layout.route, "cancelled": cancelled.name,
	}


def cleanup(doctype):
	frappe.set_user("Administrator")
	if not re.fullmatch(r"Checklist QA [a-zA-Z0-9]{12}", doctype):
		frappe.throw("Invalid synthetic DocType")
	if frappe.db.exists("DocType Layout", doctype + " Plain"):
		frappe.delete_doc("DocType Layout", doctype + " Plain", ignore_permissions=True, delete_permanently=True)
	for template in frappe.get_all(TEMPLATE, filters={"template_name": doctype}, pluck="name"):
		frappe.delete_doc(TEMPLATE, template, force=True, ignore_permissions=True)
	settings = frappe.get_single(SETTINGS)
	settings.set("enabled_doctypes", [row for row in settings.enabled_doctypes if row.reference_doctype != doctype])
	settings.save()
	for name in frappe.get_all(doctype, pluck="name"):
		frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, delete_permanently=True)
	for name in frappe.get_all("Custom Field", filters={"dt": doctype}, pluck="name"):
		frappe.delete_doc("Custom Field", name, force=True, ignore_permissions=True)
	frappe.delete_doc("DocType", doctype, force=True, ignore_permissions=True, delete_permanently=True)
	frappe.clear_cache(doctype=doctype)
	return True


def add_sample(doctype, name):
	frappe.set_user("Administrator")
	if not doctype.startswith("Checklist QA "):
		frappe.throw("Invalid synthetic DocType")
	doc = frappe.get_doc(doctype, name)
	if doc.get(LISTS):
		return api.detail(doctype, name)
	first = api.prepare_list(doctype, name, "Release")
	second = api.prepare_list(doctype, name, "Access")
	return api.save(doctype, name, str(doc.modified), {
		"lists": [first["list"], second["list"]],
		"items": [
			{"checklist_key": first["list"]["checklist_key"], "subject": "Collect files", "completed": 1},
			{"checklist_key": first["list"]["checklist_key"], "subject": "Sign acceptance", "completed": 0},
			{"checklist_key": second["list"]["checklist_key"], "subject": "Send access", "completed": 1},
		],
	})
