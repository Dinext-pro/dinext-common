"""Live Desk announcements selected from the current user's accessible publications."""

from datetime import timedelta
from hashlib import sha256

import frappe
from frappe import _
from frappe.realtime import get_site_room
from frappe.utils import get_datetime, now_datetime

from dinext_common.portal.access import (
	DATE_FIELDS, FILTER_FIELDS, TEXT_FIELDS, eligible_record, form_route, readable_fields, text,
	validate_field, validate_source,
)

SETTINGS = "Desk Announcement Settings"
EVENT = "dinext_desk_announcement_changed"


def settings():
	if not frappe.db.exists("DocType", SETTINGS, cache=True):
		return None
	return frappe.get_cached_doc(SETTINGS)


def validate(config):
	if not config.enabled:
		return
	meta = validate_source(config.document_type)
	validate_field(meta, config.headline_field, TEXT_FIELDS, required=True)
	validate_field(meta, config.urgency_field, FILTER_FIELDS, required=True)
	validate_field(meta, config.state_field, FILTER_FIELDS)
	validate_field(meta, config.starts_field, DATE_FIELDS)
	validate_field(meta, config.ends_field, DATE_FIELDS)
	for field, target in ((config.audience_field, "Role"), (config.company_field, "Company")):
		validate_field(meta, field, {"Link"})
		if field and meta.get_field(field).options != target:
			frappe.throw(_("Field {0} must link to {1}.").format(field, target))
	if not config.urgency_value or bool(config.state_field) != bool(config.state_value):
		frappe.throw(_("Set the urgency value and both parts of the optional publication rule."))


def add_to_boot(bootinfo):
	config = settings()
	bootinfo.dinext_live_announcements = bool(config and config.enabled)


def invalidate():
	frappe.publish_realtime(EVENT, room=get_site_room(), after_commit=True)


def on_source_change(doc, method=None, *args, **kwargs):
	if frappe.flags.in_install or frappe.flags.in_migrate:
		return
	config = settings()
	if config and config.enabled and config.document_type == doc.doctype:
		invalidate()


def _companies(user):
	from frappe.permissions import get_user_permissions

	companies = {row["doc"] for row in get_user_permissions(user).get("Company", [])}
	if companies:
		return companies
	if frappe.db.exists("DocType", "Employee"):
		return set(frappe.get_all("Employee", filters={"user_id": user, "status": "Active"}, pluck="company"))
	return set()


@frappe.whitelist(methods=["GET"])
def current():
	config = settings()
	user = frappe.session.user
	if not config or not config.enabled or user == "Guest":
		return None
	roles = set(frappe.get_roles())
	if "Desk User" not in roles and user != "Administrator":
		return None
	if config.required_role and config.required_role not in roles and user != "Administrator":
		return None
	doctype = config.document_type
	if not frappe.has_permission(doctype, "read"):
		return None
	if config.headline_field not in readable_fields(doctype):
		return None

	meta = frappe.get_meta(doctype)
	now = now_datetime()
	filters = {"docstatus": ["<", 2], config.urgency_field: config.urgency_value}
	if config.state_field:
		filters[config.state_field] = config.state_value
	if config.starts_field:
		filters[config.starts_field] = ["<=", now]
	order_by = f"{config.starts_field or 'modified'} desc, modified desc, name desc"
	companies = _companies(user) if config.company_field and user != "Administrator" else set()
	start = 0

	while rows := frappe.get_list(doctype, filters=filters, pluck="name", order_by=order_by, start=start, limit=50):
		for name in rows:
			doc = eligible_record(doctype, name, filters)
			if not doc:
				continue
			audience = doc.get(config.audience_field) if config.audience_field else None
			company = doc.get(config.company_field) if config.company_field else None
			if user != "Administrator" and ((audience and audience not in roles) or (company and company not in companies)):
				continue
			expires = doc.get(config.ends_field) if config.ends_field else None
			if expires:
				expires = get_datetime(expires)
				if meta.get_field(config.ends_field).fieldtype == "Date":
					expires += timedelta(days=1)
				if expires <= now:
					continue
			headline = text(doc.get(config.headline_field))
			if headline:
				version = sha256(f"{doctype}:{name}:{doc.modified}".encode()).hexdigest()
				return {
					"headline": headline,
					"route": form_route(doctype, name),
					"version": version,
					"expires_in": (expires - now).total_seconds() if expires else None,
				}
		start += len(rows)
	return None
