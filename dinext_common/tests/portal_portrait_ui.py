"""Attach a disposable image to a synthetic Portal employee."""

from pathlib import Path

import frappe
from frappe.utils.file_manager import save_file


def attach_portrait(employee, run):
	content = Path(frappe.get_app_path("dinext_common", "public", "images", "workflow-icons", "education.png"))
	file = save_file(f"portal-avatar-{run}.png", content.read_bytes(), "Employee", employee, df="image")
	frappe.db.set_value("Employee", employee, "image", file.file_url)
	return file.name
