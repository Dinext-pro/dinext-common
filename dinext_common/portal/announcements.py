"""Live Desk announcements selected from the current user's accessible publications."""

import re
from datetime import timedelta
from hashlib import sha256

import frappe
from frappe import _
from frappe.realtime import get_site_room
from frappe.utils import get_datetime, now_datetime

from dinext_common.portal import news

from dinext_common.portal.access import (
	DATE_FIELDS,
	FILTER_FIELDS,
	TEXT_FIELDS,
	eligible_record,
	form_route,
	readable_fields,
	text,
	validate_field,
	validate_source,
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
	validate_field(meta, config.publication_end_field, DATE_FIELDS)
	if config.notification:
		rule = frappe.get_doc("Notification", config.notification)
		if not valid_rule(rule, config):
			frappe.throw(
				_("Select a Custom system notification of type Alert for the configured document type.")
			)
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


def valid_rule(rule, config):
	return (
		rule.document_type == config.document_type
		and rule.channel == "System Notification"
		and rule.event == "Custom"
		and rule.notification_type == "Alert"
	)


def _end(doc, field):
	value = doc.get(field) if field else None
	if value:
		return get_datetime(value) + timedelta(days=int(doc.meta.get_field(field).fieldtype == "Date"))


def expiry(config, doc):
	return min(
		(value for field in (config.ends_field, config.publication_end_field) if (value := _end(doc, field))),
		default=None,
	)


def validate_period(doc, method=None, *args, **kwargs):
	if frappe.flags.in_install or frappe.flags.in_migrate:
		return
	config = settings()
	if not config or config.document_type != doc.doctype or not config.publication_end_field:
		return
	end = _end(doc, config.publication_end_field)
	start = doc.get(config.starts_field) if config.starts_field else None
	if end and start and get_datetime(start) >= end:
		frappe.throw(_("The publication end must be later than its start."))


def prevent_sharing(doc, method=None, *args, **kwargs):
	config = settings()
	if config and config.document_type == doc.doctype and config.publication_end_field:
		frappe.throw(_("Access to timed publications is managed through roles."))


def on_source_change(doc, method=None, *args, **kwargs):
	if (
		frappe.flags.in_install
		or frappe.flags.in_migrate
		or (frappe.flags.in_import and doc.doctype == "DocType")
	):
		return
	config = settings()
	if config and config.enabled and config.document_type == doc.doctype:
		invalidate()
		if config.notification:
			from dinext_common.portal.delivery import schedule

			schedule(config, doc, method, args)


def audience_allowed(config, doc, user):
	roles = set(frappe.get_roles(user))
	if user == "Administrator":
		return True
	if "Desk User" not in roles or (config.required_role and config.required_role not in roles):
		return False
	role = doc.get(config.audience_field) if config.audience_field else None
	company = doc.get(config.company_field) if config.company_field else None
	return (not role or role in roles) and (not company or company in _companies(user))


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
	fields = readable_fields(doctype)
	if config.headline_field not in fields:
		return None

	now = now_datetime()
	filters = {"docstatus": 1 if doctype == news.ARTICLE else ["<", 2], config.urgency_field: config.urgency_value}
	if config.state_field:
		filters[config.state_field] = config.state_value
	if config.starts_field:
		filters[config.starts_field] = ["<=", now]
	order_by = f"{config.starts_field or 'modified'} desc, modified desc, name desc"
	start = 0

	while rows := frappe.get_list(
		doctype, filters=filters, pluck="name", order_by=order_by, start=start, limit=50
	):
		for name in rows:
			doc = eligible_record(doctype, name, filters)
			if not doc:
				continue
			if doctype == news.ARTICLE and not news.is_published(doc, now):
				continue
			if not audience_allowed(config, doc, user):
				continue
			expires = expiry(config, doc)
			if expires and expires <= now:
				continue
			headline = text(doc.get(config.headline_field))
			if headline:
				version = sha256(f"{doctype}:{name}:{doc.modified}".encode()).hexdigest()
				announcement = {
					"headline": headline,
					"route": form_route(doctype, name),
					"version": version,
					"expires_in": (expires - now).total_seconds() if expires else None,
				}
				if "background_color" in fields:
					color_field = doc.meta.get_field("background_color")
					color = doc.get("background_color")
					if (
						color_field
						and color_field.fieldtype == "Color"
						and isinstance(color, str)
						and re.fullmatch(r"#[0-9a-fA-F]{6}", color)
					):
						announcement["background_color"] = color
				return announcement
		start += len(rows)
	return None
