"""Site-local controls on personal changes to a shared dashboard."""

import frappe
from frappe.desk.doctype.workspace.workspace import is_workspace_manager

from . import layouts
from .permissions import require

FIELDS = ("lock_layout", "lock_add", "lock_remove")
PLACEMENT = (layouts.PLACING - {"removed"}) | {"columns", "spacing"}


def can_configure(page):
	return bool(
		page.public
		and (is_workspace_manager() or "System Manager" in frappe.get_roles())
		and frappe.has_permission("Workspace", "write", doc=page.name)
	)


def values(base):
	return frappe._dict({field: bool(base and base.get(field)) for field in FIELDS})


def settings(base):
	return {"values": values(base), "revision": str(base.modified) if base else "0"}


def is_section(context, row):
	if "kind" in row:
		return row["kind"] == "section"
	return (context.safe(row) or {}).get("kind") == "section"


def split(context, saved):
	"""Keep suppressed overrides out of rendering and editor patches, but never discard them."""
	locks = context.restrictions
	if not any(locks.values()):
		return saved, {}
	visible, deferred = {}, {}
	extras = saved.keys() - context.defaults.keys()
	hidden = {
		key for key in extras if locks.lock_add or (locks.lock_layout and is_section(context, saved[key]))
	}
	for key, row in saved.items():
		if key in hidden:
			deferred[key] = row
			continue
		skip = set()
		if locks.lock_layout:
			skip.update(PLACEMENT)
			if row.get("removed") and is_section(context, context.defaults.get(key, {})):
				skip.add("removed")
		if locks.lock_remove:
			skip.add("removed")
		if row.get("parent") in hidden:
			# The target section is a personal addition. Use the shared parent until it returns.
			skip.add("parent")
		for field, value in row.items():
			target = deferred if field in skip else visible
			target.setdefault(key, {})[field] = value
	return visible, deferred


def for_storage(context, edited):
	if not context.deferred:
		return edited
	result = {}
	# Preserve insertion order, including personal widgets that are temporarily hidden.
	for key in dict.fromkeys((*context.saved, *edited)):
		if key not in edited and key in context.layer and key not in context.defaults:
			continue  # The user deliberately deleted their own visible widget.
		row = {**context.deferred.get(key, {}), **edited.get(key, {})}
		if row:
			result[key] = row
	return result


def can_reset(context):
	locks = context.restrictions
	if locks.lock_remove and context.layer.keys() - context.defaults.keys():
		return False
	return not (locks.lock_add and any(row.get("removed") for row in context.layer.values()))


def validate(context, patch, before, after):
	"""Check actual membership too. Removing a section or resetting can change multiple rows."""
	locks = context.restrictions
	if locks.lock_add:
		require(patch.keys() <= context.defaults.keys())
		require(after.keys() <= before.keys())
	if locks.lock_remove:
		require(before.keys() <= after.keys())
	if locks.lock_layout:
		original = {key for key, row in before.items() if row["kind"] == "section"}
		require(original == {key for key, row in after.items() if row["kind"] == "section"})
	for key, change in patch.items():
		require(key not in context.deferred or key in context.defaults or key in context.layer)
		if key in before and key in after:
			require(before[key]["kind"] == after[key]["kind"])
		if change:
			require(not locks.lock_remove or "removed" not in change)
			require(not locks.lock_layout or not PLACEMENT.intersection(change))
