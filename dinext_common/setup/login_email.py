"""Install defaults for Frappe's two account-access emails."""

import hashlib
import json

import frappe

WELCOME_TEMPLATE = "Dinext Welcome Email"
RESET_TEMPLATE = "Dinext Reset Password"
DEFAULT_TEMPLATES = {
	"welcome_email_template": WELCOME_TEMPLATE,
	"reset_password_template": RESET_TEMPLATE,
}

# Exact content shipped by the first-access prototype, commit da0c2038098d.
LEGACY_TEMPLATES = {
	WELCOME_TEMPLATE: {
		"Dinext Welcome Email (RU)": "7cbdcc25bfcfec6a31755ab62c133bc173cd9117ab8b36febd1b8adf7c4f604f",
		"Dinext Welcome Email (EN)": "a74f909f1a24c8084e76727cf95b4b591c7be2d4193ea85cd08c43016ae767e5",
	},
	RESET_TEMPLATE: {
		"Dinext Reset Password (RU)": "a26a389eb5dee2fbfe592def76ffbd2e227e07dc4e5b9882e0b8a28e9cf3fb95",
		"Dinext Reset Password (EN)": "e3cb48541def778f59199f53fa35fcb6d68285e7da8a1e9e5271ec914711a905",
	},
}

# Retain the fingerprint of each shipped version when revising a fixture.
LOGIN_TEMPLATE_VERSIONS = {
	WELCOME_TEMPLATE: (
		"35862adf07cd26e2e6988e2f0b9d8ea060432c36d5a52fb2b1f32a0ff355174a",
		"1908151008145e83b702f5c7fe21985a144b9c71d438c8a85a1c92c9e9f518d0",
	),
	RESET_TEMPLATE: (
		"710bf60dc15251e23f19d89a0982f25bf8fd1e2ffaaceac6ddb66c3be9740666",
		"4ab4dc151f36c5ad1dcbe02f6f8b6b23cc68bd53ec66c47871540b0c464a493c",
	),
}


def template_fingerprint(template):
	values = [template.get(field) or "" for field in ("subject", "response_html", "response")]
	values.append(int(bool(template.get("use_html"))))
	return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()


def is_known_login_template(name, template):
	return name in LOGIN_TEMPLATE_VERSIONS and template_fingerprint(template) in LOGIN_TEMPLATE_VERSIONS[name]


def assign_default_templates():
	"""Set missing defaults and replace assignments to unchanged prototype templates."""
	for field, default in DEFAULT_TEMPLATES.items():
		if not frappe.db.exists("Email Template", default):
			continue
		assigned = frappe.db.get_single_value("System Settings", field)
		if assigned:
			fingerprint = LEGACY_TEMPLATES[default].get(assigned)
			if not fingerprint or not frappe.db.exists("Email Template", assigned):
				continue
			if template_fingerprint(frappe.get_doc("Email Template", assigned)) != fingerprint:
				continue
		frappe.db.set_single_value("System Settings", field, default)
		frappe.local.system_settings = None

