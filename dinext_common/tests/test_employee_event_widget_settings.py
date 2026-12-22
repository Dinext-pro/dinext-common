"""Desk contracts for approved widget settings and the Single upgrade."""

import json
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.dinext_dashboard import api, layouts, shared_settings
from dinext_common.portal import employee_events, retire_employee_event_settings as migration


def options(days):
	return json.dumps({"days": days})


class TestEmployeeEventWidgetSettings(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		title = "Event Widget Fixture " + uuid4().hex[:10]
		page = frappe.get_doc(
			doctype="Workspace", title=title, label=title, public=1, content="[]"
		).insert(ignore_permissions=True)
		self.workspace = page.name
		api.set_enabled(page.name, 1)

	def save(self, changes, *, shared=1):
		page = api.get_dashboard(self.workspace, shared=shared)
		api.save_layout(self.workspace, page["revision"], changes, shared=shared)

	def test_independent_instances_use_only_approved_settings(self):
		recent = {"kind": "portal_anniversaries", "roles": ["Employee"], "disabled": False, "options": options(7)}
		later = {"kind": "portal_anniversaries", "roles": ["Blogger"], "disabled": False, "options": options(45)}
		self.save({"user-recent": recent, "user-later": later})
		with patch.object(
			employee_events, "anniversaries",
			side_effect=lambda workspace, options: {"items": [{"days": options["days"]}]},
		) as load:
			for role, key, days in (("Employee", "user-recent", 7), ("Blogger", "user-later", 45)):
				with patch.object(frappe, "get_roles", return_value=["Desk User", role]):
					rows = api.get_dashboard(self.workspace)["widgets"]
					self.assertEqual([(row["id"], row["data"]) for row in rows], [(key, {"items": [{"days": days}]})])
					self.assertNotIn("options", rows[0])
					with self.assertRaises(frappe.PermissionError):
						self.save({key: {"options": options(100)}}, shared=0)
			published = api.get_dashboard(self.workspace, shared=1, include_published_content=1)
			self.assertEqual(
				{row["id"]: row["data"] for row in published["widgets"]},
				{"user-recent": {"items": [{"days": 7}]}, "user-later": {"items": [{"days": 45}]}},
			)
			with patch.object(frappe, "get_roles", return_value=["Desk User", "Workspace Manager", "Employee"]):
				rows = api.get_dashboard(self.workspace, shared=1, include_published_content=1)["widgets"]
				unavailable = next(row for row in rows if row["id"] == "user-later")
				self.assertTrue(unavailable["unavailable"])
				self.assertNotIn("data", unavailable)
			actual = load.call_count
			draft = api.get_dashboard(
				self.workspace, shared=1, include_published_content=1, patch={"user-recent": {"options": options(365)}}
			)
			preview = api.preview_widget(self.workspace, definition={"kind": "portal_anniversaries", **later})
			self.assertEqual(draft["widgets"][0]["data"], {"items": []})
			self.assertEqual(preview["data"], {"items": []})
			self.assertEqual(load.call_count, actual)

	def test_workspace_manager_can_move_but_cannot_enable_employee_events(self):
		self.save({"user-event": {"kind": "portal_new_colleagues", "disabled": True}})
		with patch.object(frappe, "get_roles", return_value=["Desk User", "Workspace Manager", "Employee"]):
			self.save({"user-event": {"x": 2}})
			with self.assertRaises(frappe.PermissionError):
				self.save({"user-event": {"roles": ["Employee"], "disabled": False, "options": options(30)}})
		edited = layouts.changes(layouts.get_layout(self.workspace, layouts.PUBLIC))["user-event"]
		self.assertEqual(edited["x"], 2)
		self.assertTrue(edited[shared_settings.KEY]["disabled"])

	def test_copies_and_export_exclude_publication_settings(self):
		self.save({
			"user-event": {"kind": "portal_anniversaries", "roles": ["Employee"], "disabled": False},
		})
		self.assertNotIn(shared_settings.KEY, api.export_dashboard(self.workspace)["widgets"]["user-event"])
		preset = api.save_preset(
			self.workspace, "Event appearance",
			{"kind": "portal_anniversaries", "accent": "green", "options": options(100)},
		)
		stored = frappe.get_doc(layouts.PRESET, preset)
		self.assertEqual(json.loads(stored.definition), {"kind": "portal_anniversaries", "accent": "green"})
		name = self.workspace + " Copy"
		with patch.object(employee_events, "anniversaries", return_value={"items": []}):
			api.create_dashboard(name, self.workspace, public=1)
		self.assertEqual(api.get_dashboard(name)["widgets"], [])
		row = api.get_dashboard(name, shared=1)["widgets"][0]
		self.assertTrue(row["disabled"])
		self.assertEqual(row["roles"], [])

	def test_upgrade_preserves_old_audiences_and_personal_placements_once(self):
		values = {"anniversary_enabled": 1, "anniversary_days": 17}
		role = frappe._dict(parentfield="anniversary_roles", role="Employee")
		legacy = migration.legacy_settings(values, [role])
		shared = {
			"user-event": {"kind": "portal_anniversaries", "x": 4, "roles": ["Blogger"]},
			"user-removed": {"kind": "portal_anniversaries", "removed": True},
		}
		personal = {"user-event": {"w": 5}, "user-personal": {"kind": "portal_anniversaries", "w": 3}}
		strict = migration.migrate_rows(shared, {}, legacy, {})
		self.assertEqual(strict["user-event"]["x"], 4)
		self.assertEqual(strict["user-event"][shared_settings.KEY]["legacy_roles"], ["Blogger"])
		self.assertEqual(strict["user-event"][shared_settings.KEY]["roles"], ["Employee"])
		self.assertEqual(strict["user-removed"], shared["user-removed"])
		transferred = migration.migrate_rows(personal, shared, legacy, {}, personal=True)
		self.assertEqual(transferred["user-event"], {"w": 5})
		self.assertEqual(transferred["user-personal"][shared_settings.KEY]["options"], options(17))
		self.assertEqual(migration.migrate_rows(strict, {}, legacy, {}), strict)
		self.assertEqual(migration.migrate_rows(transferred, strict, legacy, {}, personal=True), transferred)


	def test_repeated_upgrade_keeps_the_saved_period_and_layout(self):
		rows = {"user-event": {"kind": "portal_anniversaries", "x": 3, "roles": ["Blogger"]}}
		layouts.write(self.workspace, layouts.PUBLIC, rows, restrictions={"lock_add": 1})
		rule = frappe._dict(parentfield="anniversary_roles", role="Employee")
		legacy = migration.legacy_settings({"anniversary_days": 21, "anniversary_enabled": 1}, [rule])

		def layout():
			return layouts.get_layout(self.workspace, layouts.PUBLIC)

		def migrate():
			migration.migrate_workspace(self.workspace, {layouts.PUBLIC: layout()}, {}, legacy, {})

		migrate()
		old = layouts.changes(layout())["user-event"]
		self.assertEqual(old[shared_settings.KEY]["options"], options(21))
		self.assertEqual(old[shared_settings.KEY]["legacy_roles"], ["Blogger"])
		self.save({"user-event": {"options": options(63)}})
		expected = layout().definition
		migrate()
		current = layout()
		self.assertEqual(current.definition, expected)
		self.assertTrue(current.lock_add)

	def test_personal_draft_respects_hidden_widgets_with_addition_locked(self):
		self.save({
			"user-heading": {"kind": "header", "title": "Shared"},
			"user-off": {"kind": "portal_anniversaries", "disabled": True},
		})
		rows = layouts.changes(layouts.get_layout(self.workspace, layouts.PUBLIC))
		layouts.write(self.workspace, layouts.PUBLIC, rows, restrictions={"lock_add": 1})
		with patch.object(frappe, "get_roles", return_value=["Desk User", "Employee"]):
			result = api.get_dashboard(self.workspace, patch={"user-heading": {"title": "Personal"}})
		self.assertEqual([(row["id"], row["title"]) for row in result["widgets"]], [("user-heading", "Personal")])

	def test_missing_legacy_period_cannot_enable_publication(self):
		role = frappe._dict(parentfield="anniversary_roles", role="Employee")
		config = migration.legacy_settings({"anniversary_enabled": 1}, [role])["portal_anniversaries"]
		self.assertTrue(config["disabled"])
		self.assertEqual(json.loads(config["options"]), {"days": 30})

	def test_existing_personal_preset_preserves_the_shared_audience(self):
		preset = api.save_preset(
			self.workspace, "Event appearance", {"kind": "portal_anniversaries", "accent": "green"},
			public=1,
		)
		self.assertIn(
			{"preset": preset},
			[row["definition"] for row in api.get_catalog(self.workspace, shared=1, include_records=0)],
		)
		self.assertNotIn(
			{"preset": preset},
			[row["definition"] for row in api.get_catalog(self.workspace, include_records=0)],
		)
		shared = {"user-event": {"kind": "portal_anniversaries", "roles": ["Blogger"]}}
		personal = {"user-event": {"preset": preset, "w": 3}}
		legacy = migration.legacy_settings(
			{"anniversary_days": 17, "anniversary_enabled": 1},
			[frappe._dict(parentfield="anniversary_roles", role="Employee")],
		)
		presets = {preset: {"kind": "portal_anniversaries", "accent": "green"}}
		layouts.write(self.workspace, layouts.PUBLIC, migration.migrate_rows(shared, {}, legacy, presets))
		converted = migration.migrate_rows(personal, shared, legacy, presets, personal=True)
		layouts.write(self.workspace, frappe.session.user, converted)
		self.assertEqual(converted["user-event"][shared_settings.KEY]["legacy_roles"], ["Blogger"])
		with patch.object(employee_events, "anniversaries", return_value={"items": []}):
			with patch.object(frappe, "get_roles", return_value=["Desk User", "Employee"]):
				self.assertEqual(api.get_dashboard(self.workspace)["widgets"], [])
			with patch.object(frappe, "get_roles", return_value=["Desk User", "Employee", "Blogger"]):
				row = api.get_dashboard(self.workspace)["widgets"][0]
				self.assertEqual((row["w"], row["accent"]), (3, "green"))
