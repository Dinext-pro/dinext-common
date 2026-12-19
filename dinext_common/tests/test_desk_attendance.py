from datetime import date
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.installer import init_singles
from frappe.tests.utils import FrappeTestCase

from dinext_common.portal import attendance as stats


class TestDeskAttendance(FrappeTestCase):
	def test_installer_single_save_does_not_complete_initialization(self):
		get_all = frappe.get_all

		def only_attendance_single(doctype, *args, **kwargs):
			if doctype == "DocType" and kwargs.get("filters") == {"issingle": True}:
				return [stats.SETTINGS]
			return get_all(doctype, *args, **kwargs)

		savepoint = "attendance_installer_single"
		frappe.db.savepoint(savepoint)
		try:
			frappe.db.delete("Desk Attendance Workspace", {"parent": stats.SETTINGS})
			frappe.db.delete("Singles", {"doctype": stats.SETTINGS})
			with (
				patch.dict(frappe.flags, {"in_install": "dinext_common"}),
				patch.object(frappe, "get_all", side_effect=only_attendance_single),
				patch.object(frappe.db, "set_default") as finalize,
			):
				init_singles()
			finalize.assert_not_called()
			self.assertFalse(frappe.get_single(stats.SETTINGS).time_zone)
		finally:
			frappe.db.rollback(save_point=savepoint)
			frappe.clear_document_cache(stats.SETTINGS)

	def test_defaults_are_completed_after_workspace_provisioning(self):
		config = frappe.new_doc(stats.SETTINGS, enabled=0, workspaces=[])
		frappe.get_meta("Desk Attendance Workspace")
		with (
			patch.object(stats.frappe.db, "get_default", return_value=None) as marker,
			patch.object(stats.frappe.db, "set_default") as initialize,
			patch.object(stats.frappe, "get_single", return_value=config),
			patch.object(stats.frappe, "get_all", return_value=["My Cabinet", "My Team"]) as available,
			patch.object(config, "save") as save,
		):
			stats.ensure_default_workspaces()
			available.assert_called_once_with(
				"Workspace", filters={"name": ("in", stats.DEFAULT_WORKSPACES), "public": 1, "is_hidden": 0},
				pluck="name",
			)
			self.assertEqual([row.workspace for row in config.workspaces], ["My Team", "My Cabinet"])
			initialize.assert_called_once_with(stats.WORKSPACES_INITIALIZED, "pending")

			marker.return_value = "pending"
			available.return_value = list(reversed(stats.DEFAULT_WORKSPACES))
			stats.ensure_default_workspaces()
			self.assertEqual([row.workspace for row in config.workspaces], list(stats.DEFAULT_WORKSPACES))
			self.assertEqual(config.enabled, 0)
			initialize.assert_called_with(stats.WORKSPACES_INITIALIZED, 1)
			self.assertEqual(save.call_count, 2)

			marker.return_value = 1
			stats.ensure_default_workspaces()
			self.assertEqual(save.call_count, 2)

	def test_defaults_recover_an_unvalidated_installer_placeholder(self):
		config = frappe.new_doc(stats.SETTINGS, enabled=0, workspaces=[])
		with (
			patch.object(stats.frappe.db, "get_default", return_value="1"),
			patch.object(stats.frappe.db, "set_default") as finalize,
			patch.object(stats.frappe, "get_single", return_value=config),
			patch.object(stats.frappe, "get_all", return_value=stats.DEFAULT_WORKSPACES),
			patch.object(config, "save") as save,
		):
			stats.ensure_default_workspaces()
		self.assertEqual([row.workspace for row in config.workspaces], list(stats.DEFAULT_WORKSPACES))
		self.assertFalse(config.enabled)
		save.assert_called_once_with(ignore_permissions=True)
		finalize.assert_called_once_with(stats.WORKSPACES_INITIALIZED, 1)

	def test_manually_clearing_workspaces_finishes_initialization(self):
		config = frappe.new_doc(stats.SETTINGS, enabled=0, time_zone="UTC", workspaces=[])
		with (
			patch.object(stats.frappe.db, "get_default", return_value="pending") as marker,
			patch.object(stats.frappe.db, "set_default") as initialize,
			patch.object(stats.frappe.cache, "delete_key"),
			patch.object(config, "save") as save,
		):
			config.on_update()
			initialize.assert_called_once_with(stats.WORKSPACES_INITIALIZED, 1)
			marker.return_value = initialize.call_args.args[1]
			stats.ensure_default_workspaces()
			self.assertEqual(config.workspaces, [])
			save.assert_not_called()

	def test_existing_selection_is_kept_during_initialization(self):
		config = frappe.new_doc(stats.SETTINGS, enabled=1, workspaces=[])
		config.append("workspaces", {"workspace": "Projects"})
		with (
			patch.object(stats.frappe.db, "get_default", return_value=None),
			patch.object(stats.frappe.db, "set_default") as initialize,
			patch.object(stats.frappe, "get_single", return_value=config),
			patch.object(config, "save") as save,
		):
			stats.ensure_default_workspaces()
			self.assertEqual([row.workspace for row in config.workspaces], ["Projects"])
			self.assertEqual(config.enabled, 1)
			save.assert_not_called()
			initialize.assert_called_once_with(stats.WORKSPACES_INITIALIZED, 1)

	def test_disabled_unselected_and_denied_are_not_visits(self):
		config = frappe._dict(enabled=0, workspaces=[frappe._dict(workspace="Dinext")])
		with (
			patch.object(stats, "settings", return_value=config),
			patch.object(stats, "visible_pages", return_value={}),
			patch.object(stats, "document_reference") as identity,
		):
			stats.record_visit("Dinext", str(uuid4()))
			config.enabled = 1
			stats.record_visit("Settings", str(uuid4()))
			with self.assertRaises(frappe.PermissionError):
				stats.record_visit("Dinext", str(uuid4()))
			identity.assert_not_called()

	def test_report_only_access_requires_concrete_standard_report(self):
		report = frappe._dict(
			doctype="Report", name=stats.REPORTS[0], module="Dinext Portal",
			ref_doctype=stats.VISIT, is_standard="Yes", report_type="Script Report",
			report_name=stats.REPORTS[0], filters=[], query="must not be returned",
			is_permitted=lambda: True,
		)
		target = frappe._dict(kind="Report", name=report.name)
		with (
			patch.object(frappe, "get_roles", return_value=["System Manager"]) as roles,
			patch.object(stats, "is_attendance_report", return_value=True),
			patch.object(stats, "get_report_doc", return_value=report),
			patch.object(frappe, "get_cached_doc", return_value=report),
			patch.object(frappe, "response", frappe._dict(docs=[])),
		):
			self.assertTrue(stats.report_access(target, "report_metadata"))
			stats.report_metadata(report.name)
			self.assertNotIn("query", frappe.response.docs[0])
			report.ref_doctype = "User"
			self.assertFalse(stats.report_access(target, "report_metadata"))
			with self.assertRaises(frappe.PermissionError):
				stats.report_metadata(report.name)
			roles.return_value = ["Workspace Manager"]
			self.assertFalse(stats.report_access(target, "report_metadata"))
			with self.assertRaises(frappe.PermissionError):
				stats.report_metadata(report.name)

	def test_report_only_metadata_for_authorized_saved_attendance_view(self):
		source = frappe._dict(
			name="Desk Attendance", ref_doctype=stats.VISIT, is_standard="Yes",
			report_type="Script Report", is_permitted=lambda: True,
		)
		saved = frappe._dict(
			doctype="Report", name="My Saved Attendance", ref_doctype=stats.VISIT, is_standard="No",
			report_type="Custom Report", reference_report=source.name,
			is_permitted=lambda: True, json='{"filters": {"private": "settings"}}',
		)
		target = frappe._dict(kind="Report", name=saved.name)
		with (
			patch.object(frappe, "get_roles", return_value=["System Manager"]),
			patch.object(stats, "is_attendance_report", return_value=True),
			patch.object(stats, "get_report_doc", return_value=source) as resolve,
			patch.object(frappe, "get_cached_doc", side_effect=lambda _doctype, name: {source.name: source, saved.name: saved}[name]),
			patch.object(frappe, "response", frappe._dict(docs=[])),
		):
			self.assertTrue(stats.report_access(target, "report_metadata"))
			stats.report_metadata(saved.name)
			self.assertEqual(frappe.response.docs[0]["name"], saved.name)
			self.assertEqual(frappe.response.docs[0]["reference_report"], source.name)
			self.assertNotIn("json", frappe.response.docs[0])
			saved.reference_report = saved.name
			resolve.reset_mock()
			self.assertFalse(stats.report_access(target, "report_metadata"))
			resolve.assert_not_called()

	def test_administrative_data_is_private(self):
		original = frappe.session.user
		try:
			frappe.session.user = "viewer@example.invalid"
			for role in ("Workspace Manager", "Employee", "Guest"):
				with patch.object(frappe, "get_roles", return_value=[role]):
					for method in (stats.attendance, stats.popularity, stats.status_card, stats.week_card, stats.today_card):
						with self.assertRaises(frappe.PermissionError):
							method()
		finally:
			frappe.session.user = original

	def test_server_buckets_deduplication_and_distinct_visitors(self):
		# Transaction-local synthetic records only. Never enable collection on the site.
		start, end = date(2094, 12, 29), date(2095, 1, 4)
		page = frappe._dict(name="Dinext", public=1, is_hidden=0)
		config = frappe._dict(enabled=1, workspaces=[frappe._dict(workspace=page.name)])
		visitor_a, visitor_b = str(uuid4()), str(uuid4())
		with (
			patch.object(stats, "settings", return_value=config),
			patch.object(stats, "visible_pages", return_value={}),
			patch.object(stats, "allowed_page", return_value=page),
			patch.object(stats, "document_reference", return_value=visitor_a) as identity,
			patch.object(stats, "today", return_value=start) as day,
		):
			token = str(uuid4())
			stats.record_visit(page.name, token)
			stats.record_visit(page.name, token)
			stats.record_visit(page.name, str(uuid4()))
			identity.return_value = visitor_b
			stats.record_visit(page.name, str(uuid4()))
			identity.return_value = visitor_a
			day.return_value = date(2094, 12, 30)
			stats.record_visit(page.name, str(uuid4()))
			stats.record_visit(page.name, token)
			saved = frappe.get_single(stats.SETTINGS)
			saved._doc_before_save = frappe._dict(time_zone="UTC")
			saved.time_zone = "Europe/Paris"
			with self.assertRaises(frappe.ValidationError):
				saved.validate()
			self.assertEqual(stats.today_card()["value"], 1)
			day.return_value = end
			self.assertEqual(stats.week_card()["value"], 2)
			filters = {"from_date": start, "to_date": end}
			_, rows, _, _, summary = stats.attendance(filters)
			self.assertEqual([row["visitors"] for row in rows], [2, 1, 0, 0, 0, 0, 0])
			self.assertEqual([row["visits"] for row in rows], [3, 1, 0, 0, 0, 0, 0])
			self.assertEqual(summary[0]["value"], 2)
			result = stats.popularity(filters)[1]
			self.assertEqual([(row["visits"], row["visitors"]) for row in result], [(4, 2)])
			config.enabled = 0
			stats.record_visit(page.name, str(uuid4()))
			self.assertEqual(stats.today_card()["value"], 0)
			self.assertTrue(stats.attendance(filters)[2])
