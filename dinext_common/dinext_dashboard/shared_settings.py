"""Publication settings owned by a shared dashboard, stored on the widget instance."""

import json

import frappe

from .permissions import require

KEY = "_shared_settings"
FIELDS = ("roles", "disabled", "options")


def saved(row, kind):
	# This key is deliberately absent from the layout input schema. A preset or
	# reference can supply appearance but does not authorize publication.
	config = row.get(KEY)
	if isinstance(config, dict) and config.get("kind") == kind:
		return config
	return {"kind": kind, "roles": [], "disabled": True, "options": "{}"}


def can_configure(context, spec):
	return context.shared and spec["configure_role"] in frappe.get_roles()


def update(spec, previous, change):
	config = {**previous, **{f: change[f] for f in FIELDS if f in change}}
	config["roles"] = list(dict.fromkeys(config["roles"] or []))
	config["disabled"] = bool(config["disabled"])
	require(all(frappe.db.exists("Role", name) for name in config["roles"]))
	# Keep both old audience filters until the administrator chooses a new one.
	if set(config["roles"]) != set(previous["roles"]):
		config.pop("legacy_roles", None)
	config["options"] = frappe.get_attr(spec["validate_settings"])(previous, config, change)
	return config


def appearance(row):
	return {k: v for k, v in row.items() if k not in {*FIELDS, KEY}}
