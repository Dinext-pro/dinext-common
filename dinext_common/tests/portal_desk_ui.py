"""Synthetic fixtures used by the Desk Cypress flow."""

from secrets import token_urlsafe

import frappe
from frappe.contacts.doctype.contact.contact import get_contact_name
from frappe.sessions import clear_sessions
from frappe.utils import add_days, getdate

from dinext_common.portal import announcements, search_settings

FIXTURE = "dinext:portal-desk-ui"
ROLE_PREFIX = "Portal Bulletin Reader "
NEWS = "Срочно возобновлена работа внутренней связи"
STAFF = "Соловьева Марина Олеговна"
PRIVATE = "Соловьева Надежда Викторовна"


def _note(title, public):
	return (
		frappe.get_doc(
			{
				"doctype": "Note",
				"title": title,
				"public": public,
				"content": title + ". Порядок согласования договоров и условия внутреннего обслуживания.",
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _assign(doc, values):
	doc.update(
		{k: v for k, v in values.items() if doc.meta.has_field(k) and k in doc.meta.get_valid_columns()}
	)
	for field in doc.meta.get_table_fields():
		if field.fieldname in values:
			# The temporary configuration replaced the original child rows.
			# Recreate them on restore instead of updating deleted identifiers.
			doc.set(
				field.fieldname,
				[
					{key: value for key, value in row.items() if key != "name"}
					for row in values[field.fieldname]
				],
			)
	doc.save(ignore_permissions=True)


def seed():
	if not (frappe.conf.developer_mode or frappe.conf.allow_tests):
		frappe.throw("Use the configured development or test bench for the portal fixture.")
	frappe.set_user("Administrator")
	cleanup()
	before = {
		"search": frappe.get_doc(search_settings.SETTINGS).as_dict(),
		"announcement": frappe.get_doc(announcements.SETTINGS).as_dict(),
	}
	run = frappe.generate_hash(length=8)
	role = ROLE_PREFIX + run
	news = NEWS + " · " + run
	fixture = {"before": before, "notes": [], "users": [], "role": role}
	frappe.cache.set_value(FIXTURE, fixture, expires_in_sec=5400)
	frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
	password = token_urlsafe(27)
	for name, reader_role in (("Илья", role), ("Виктория", "Report Manager"), ("Андрей", "System Manager")):
		email = "portal-" + frappe.generate_hash(length=12) + "@example.invalid"
		fixture["users"].append(email)
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": name,
				"language": "en",
				"user_type": "System User",
				"send_welcome_email": 0,
				"new_password": password,
				"roles": [{"role": reader_role}],
			}
		)
		# Frappe creates the contact synchronously in tests. A queued creation
		# may otherwise run after cleanup and reference a deleted fixture user.
		previous = frappe.flags.in_test
		try:
			frappe.flags.in_test = True
			user.insert(ignore_permissions=True)
		finally:
			frappe.flags.in_test = previous
	for title, public in ((STAFF, 1), (PRIVATE, 0), (news, 0)):
		fixture["notes"].append(_note(title, public))
	frappe.cache.set_value(FIXTURE, fixture, expires_in_sec=5400)
	_assign(
		frappe.get_doc(search_settings.SETTINGS),
		{
			"enabled": 1,
			"language_profiles": [{"language": "ru", "enabled": 1}],
			"providers": [],
			"related_terms": [],
		},
	)
	_assign(
		frappe.get_doc(announcements.SETTINGS),
		{
			"enabled": 1,
			"document_type": "Note",
			"headline_field": "title",
			"urgency_field": "public",
			"urgency_value": "1",
			"state_field": "title",
			"state_value": news,
			"required_role": role,
			"starts_field": "",
			"notification": "",
			"publication_end_field": "",
			"ends_field": "expire_notification_on",
			"audience_field": "",
			"company_field": "",
		},
	)
	ordinary_notes()
	frappe.db.commit()
	return {
		"manager": fixture["users"][2],
		"reader": fixture["users"][0],
		"other": fixture["users"][1],
		"password": password,
		"news": news,
		"staff": STAFF,
		"private": PRIVATE,
		"article": fixture["notes"][0],
	}


def ordinary_notes():
	"""Refresh the standard Note index only for the current fixture."""
	from frappe.desk.doctype.global_search_settings.global_search_settings import (
		get_doctypes_for_global_search,
	)
	from frappe.utils import global_search

	fixture = frappe.cache.get_value(FIXTURE, expires=True)
	if not fixture or not (frappe.conf.developer_mode or frappe.conf.allow_tests):
		raise frappe.PermissionError
	if "Note" not in get_doctypes_for_global_search():
		raise AssertionError("The standard Note search type is required for this scenario")
	frappe.set_user("Administrator")
	# Synchronize just the two fixture rows without draining another site's jobs.
	for name in fixture["notes"]:
		doc = frappe.get_doc("Note", name)
		fields = doc.meta.get_global_search_fields()
		content = " ||| ".join(
			global_search.get_formatted_value(doc.get(df.fieldname), df)
			for df in fields
			if doc.get(df.fieldname)
		)
		global_search.sync_value(
			dict(doctype="Note", name=name, content=content, published=0, title="", route="")
		)
	frappe.db.commit()
	return fixture["notes"][1]


def set_public(public, expire=False):
	frappe.set_user("Administrator")
	fixture = frappe.cache.get_value(FIXTURE, expires=True)
	news = frappe.get_doc("Note", fixture["notes"][-1])
	news.public = public
	news.expire_notification_on = add_days(getdate(), -2) if expire else None
	news.content = f"Оперативное сообщение. {frappe.utils.now()}"
	news.save(ignore_permissions=True)
	frappe.db.commit()
	return True


def cleanup():
	fixture = frappe.cache.get_value(FIXTURE, expires=True)
	if not fixture:
		return True
	frappe.set_user("Administrator")
	before_search = fixture["before"]["search"]
	_assign(frappe.get_doc(search_settings.SETTINGS), before_search)
	_assign(frappe.get_doc(announcements.SETTINGS), fixture["before"]["announcement"])
	restored = frappe.get_doc(search_settings.SETTINGS)
	for field in ("language_profiles", "related_terms"):
		if len(restored.get(field)) != len(before_search.get(field) or []):
			raise AssertionError("Search settings were not restored")
	# Saving discovers providers that have no stored row yet and leaves them disabled.
	previous_providers = {row["provider_id"]: row["enabled"] for row in before_search.get("providers") or []}
	expected_providers = {name: previous_providers.get(name, 0) for name in search_settings.registry()}
	if {row.provider_id: row.enabled for row in restored.providers} != expected_providers:
		raise AssertionError("Search provider selections were not restored")
	for name in fixture["notes"]:
		frappe.delete_doc("Note", name, ignore_missing=True, ignore_permissions=True)
	for email in fixture["users"]:
		clear_sessions(email, force=True)
		contact = get_contact_name(email)
		if contact and frappe.db.get_value("Contact", contact, "user") == email:
			frappe.delete_doc("Contact", contact, ignore_permissions=True)
		frappe.delete_doc_if_exists("User", email, force=True)
	if role := fixture.get("role"):
		frappe.delete_doc_if_exists("Role", role, force=True)
	frappe.db.commit()
	frappe.cache.delete_value(FIXTURE)
	return True
