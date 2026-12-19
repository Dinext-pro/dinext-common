from traceback import extract_stack
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_system_timezone

from dinext_common.portal.attendance import VISIT, WORKSPACES_INITIALIZED


class DeskAttendanceSettings(Document):
	def validate(self):
		self.time_zone = self.time_zone or get_system_timezone()
		try:
			ZoneInfo(self.time_zone)
		except (ZoneInfoNotFoundError, ValueError):
			frappe.throw(_("Choose a valid statistics time zone."))
		previous = self.get_doc_before_save()
		if previous and previous.time_zone and self.time_zone != previous.time_zone and frappe.db.exists(VISIT, {}):
			frappe.throw(_("The statistics time zone is fixed after the first visit."))
		if self.enabled and not self.workspaces:
			frappe.throw(_("Select at least one public workspace."))
		for row in self.workspaces:
			if not frappe.db.get_value("Workspace", row.workspace, "public"):
				frappe.throw(_("Select a public workspace."))

	def on_update(self):
		print("[DEBUG-attendance] on_update", self.flags.seeding_tracked_workspaces, [row.workspace for row in self.workspaces], [frame.name for frame in extract_stack(limit=16)], flush=True)
		if not self.flags.seeding_tracked_workspaces:
			frappe.db.set_default(WORKSPACES_INITIALIZED, 1)
		# The next Desk boot must use the updated set of tracked workspaces.
		frappe.cache.delete_key("bootinfo")
