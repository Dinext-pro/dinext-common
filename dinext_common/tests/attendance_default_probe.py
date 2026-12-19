import frappe
from unittest.mock import patch

from dinext_common.portal import attendance


def snapshot(label):
    config = frappe.get_single(attendance.SETTINGS)
    workspace_rows = frappe.get_all("Workspace", filters={"name": ("in", attendance.DEFAULT_WORKSPACES)}, fields=["name", "public", "is_hidden"])
    return {
        "label": label,
        "workspaces": workspace_rows,
        "tracked": [row.workspace for row in config.workspaces],
        "enabled": config.enabled,
        "zone_set": bool(config.time_zone),
        "marker": frappe.db.get_default(attendance.WORKSPACES_INITIALIZED),
        "hook": "dinext_common.portal.attendance.ensure_default_workspaces" in frappe.get_hooks("after_migrate"),
    }


def replay():
    before = snapshot("original")
    try:
        attendance.ensure_default_workspaces()
        natural = snapshot("after unmodified initializer")
        get_default = frappe.db.get_default
        with patch.object(frappe.db, "get_default", side_effect=lambda key, *args, **kwargs: (
            None if key == attendance.WORKSPACES_INITIALIZED else get_default(key, *args, **kwargs)
        )):
            attendance.ensure_default_workspaces()
        return [before, natural, snapshot("after replay with no marker")]
    finally:
        frappe.db.rollback()
