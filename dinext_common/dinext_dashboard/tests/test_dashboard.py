"""Exercise the RPC contract as Desk users, without replacing the shared Workspace catalog."""

import json
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.desk.form.load import run_onload
from frappe.tests.utils import FrappeTestCase

from dinext_common.dinext_dashboard import api, layouts, migration
from dinext_common.dinext_dashboard.providers.snapshot import TABLES
from dinext_common.dinext_dashboard.providers.source_settings import describe_source
from dinext_common.dinext_dashboard.providers.widgets import filters
from dinext_common.dinext_dashboard.registry import BUILTINS, Registry, provision
from dinext_common.tests.workspace_hub_access_ui import revoke, seed


def widget(page, key):
	return next(row for row in page["widgets"] if row["id"] == key)


class TestDashboard(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		# Release locks on shared Workspace metadata before the next fixture.
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.tag = "Dashboard Fixture " + uuid4().hex[:8]

	def test_migration_preserves_custom_content_and_reused_blocks(self):
		name = self.tag + " Hub"
		block = frappe.get_doc(
			doctype="Custom HTML Block",
			name=name,
			html=f'<div class="dinext-workspace-hub" data-settings-name="{self.tag}"></div>',
			script=(
				'frappe.require(["/assets/dinext_common/js/workspace_hub.js"], () => '
				"{ dinext_common.workspace_hub.mount(root_element); });"
			),
		).insert(ignore_permissions=True)
		heading = {"id": "customer", "type": "header", "data": {"text": "Customer", "col": 12}}
		old = {"id": "old", "type": "custom_block", "data": {"custom_block_name": name, "col": 12}}

		def workspace(title):
			return frappe.get_doc(
				doctype="Workspace",
				title=title,
				label=title,
				public=1,
				content=json.dumps([heading, old]),
				custom_blocks=[{"label": name, "custom_block_name": name}],
			).insert(ignore_permissions=True)

		page = workspace(self.tag)
		other = workspace(self.tag + " Copy")
		with patch.object(migration, "LEGACY_BLOCKS", {page.name: name}):
			block.db_set("style", ".customer { color: red; }")
			migration.install()
			self.assertEqual(json.loads(page.reload().content), [heading, old])
			block.db_set("style", "")
			for _ in range(2):
				migration.detach()
				migration.install()
				self.assertEqual(json.loads(page.reload().content), [heading])
				self.assertFalse(page.custom_blocks)
				self.assertEqual(json.loads(other.reload().content), [heading, old])
				self.assertIn("dashboard.embed", block.reload().script)

	def test_workspace_settings_follow_the_active_editor(self):
		doc = frappe.get_doc(
			doctype="Workspace", title=self.tag, label=self.tag, public=1, content="[]"
		).insert(ignore_permissions=True)

		def hidden_fields(page):
			run_onload(page)
			return set(page.get_onload().get("dinext_dashboard_widget_fields", ()))

		self.assertFalse(hidden_fields(doc))
		self.assertEqual(hidden_fields(frappe.get_doc("Workspace", "Dinext")), set(TABLES))
		api.set_enabled(doc.name, 1)
		self.assertEqual(hidden_fields(doc), set(TABLES))
		api.set_enabled(doc.name, 0)
		self.assertFalse(hidden_fields(doc))

	def test_personal_restrictions_preserve_inactive_changes(self):
		fixture = seed()
		name = fixture.catalog
		shared = api.get_dashboard(name, shared=1)
		api.save_layout(
			name,
			shared["revision"],
			{
				"user-shared": {"kind": "header", "title": "Shared", "x": 1, "w": 4, "h": 7, "auto_height": True},
				"user-hidden": {"kind": "spacer"},
			},
			shared=1,
		)

		def restrict(**flags):
			frappe.set_user("Administrator")
			doc = frappe.get_doc("Workspace", name)
			run_onload(doc)
			settings = doc.get_onload()["dinext_dashboard_restrictions"]
			values = {field: bool(flags.get(field)) for field in settings["values"]}
			api.set_dashboard_restrictions(name, values, settings["revision"])
			frappe.set_user(fixture.reader)
			return api.get_dashboard(name)

		frappe.set_user(fixture.reader)
		page = api.get_dashboard(name)
		api.save_layout(
			name,
			page["revision"],
			{
				"user-shared": {"x": 2, "w": 6, "title": "Personal", "auto_height": False},
				"user-hidden": {"removed": True},
				"user-extra": {"kind": "paragraph", "text": "Extra"},
			},
		)
		personal = api.get_dashboard(name)
		for mask in range(8):
			with self.subTest(mask=mask):
				page = restrict(lock_layout=mask & 1, lock_add=mask & 2, lock_remove=mask & 4)
				ids = {row["id"] for row in page["widgets"]}
				self.assertEqual("user-extra" in ids, not (mask & 2))
				self.assertEqual("user-hidden" in ids, bool(mask & 4))
				self.assertEqual(widget(page, "user-shared")["w"], 4 if mask & 1 else 6)
				self.assertEqual(widget(page, "user-shared")["title"], "Personal")
				self.assertEqual(widget(page, "user-shared")["auto_height"], bool(mask & 1))
				self.assertEqual(widget(page, "user-shared")["h"], 7)

		self.assertRaises(frappe.TimestampMismatchError, api.save_layout, name, personal["revision"], {})
		self.assertRaises(frappe.PermissionError, api.set_dashboard_restrictions, name, {}, "")
		section = next(row["id"] for row in page["widgets"] if row["kind"] == "section")
		for change in (
			{"user-extra": {"kind": "header"}},
			{"user-new": {"kind": "spacer"}},
			{"user-shared": {"removed": True}},
			{"user-shared": {"x": 3}},
			{"user-shared": {"w": 9}},
			{"user-shared": {"auto_height": False}},
			{"user-shared": {"parent": section}},
			{section: {"columns": 2}},
			{section: {"spacing": "spacious"}},
			{section: {"spacing": None}},
		):
			self.assertRaises(frappe.PermissionError, api.get_dashboard, name, patch=change)
			self.assertRaises(frappe.PermissionError, api.save_layout, name, page["revision"], change)
		api.save_layout(name, page["revision"], {"user-shared": {"title": "Edited", "accent": "blue"}})
		restored = restrict()
		row = widget(restored, "user-shared")
		self.assertEqual((row["title"], row["accent"], row["x"], row["w"]), ("Edited", "blue", 2, 6))
		self.assertEqual(widget(restored, "user-extra")["text"], "Extra")
		self.assertNotIn("user-hidden", {row["id"] for row in restored["widgets"]})

		page = restrict(lock_remove=True)
		self.assertFalse(page["can_reset"])
		self.assertRaises(frappe.PermissionError, api.save_layout, name, page["revision"], {}, reset=1)
		self.assertRaises(frappe.PermissionError, api.get_dashboard, name, patch={"user-extra": None})
		api.save_layout(name, page["revision"], {"user-more": {"kind": "spacer", "w": 4}})
		page = restrict(lock_add=True)
		self.assertFalse(page["can_reset"])
		self.assertRaises(frappe.PermissionError, api.get_dashboard, name, reset=1)
		api.save_layout(name, page["revision"], {"user-shared": {"x": 3}})

		page = restrict(lock_layout=True)
		self.assertRaises(frappe.PermissionError, api.get_dashboard, name, patch={section: {"removed": True}})
		self.assertRaises(
			frappe.PermissionError, api.get_dashboard, name, patch={"user-section": {"kind": "section"}}
		)
		api.save_layout(
			name, page["revision"], {"user-more": None, "user-label": {"kind": "header", "title": "Allowed"}}
		)
		restored = restrict()
		self.assertEqual(widget(restored, "user-shared")["x"], 3)
		self.assertEqual(widget(restored, "user-label")["title"], "Allowed")
		self.assertNotIn("user-more", layouts.changes(layouts.get_layout(name, fixture.reader)))

	def test_restrictions_require_management_and_write_access_on_an_active_shared_page(self):
		name = self.tag
		workspace = frappe.get_doc(
			doctype="Workspace", title=name, label=name, public=1, content="[]"
		).insert(ignore_permissions=True)
		locks = {"lock_layout": 1, "lock_add": 1, "lock_remove": 1}
		self.assertRaises(frappe.PermissionError, api.set_dashboard_restrictions, name, locks, "0")
		api.create_dashboard(name + " Private")
		self.assertRaises(
			frappe.PermissionError,
			api.set_dashboard_restrictions,
			name + " Private-Administrator",
			locks,
			"0",
		)
		api.set_enabled(name, 1)
		run_onload(workspace)
		settings = workspace.get_onload()["dinext_dashboard_restrictions"]
		self.assertFalse(any(settings["values"].values()))
		self.assertRaises(
			frappe.PermissionError,
			api.set_dashboard_restrictions,
			name,
			{**locks, "enabled": 0},
			settings["revision"],
		)
		updated = api.set_dashboard_restrictions(name, locks, settings["revision"])
		self.assertRaises(
			frappe.TimestampMismatchError, api.set_dashboard_restrictions, name, locks, settings["revision"]
		)
		api.set_enabled(name, 0)
		api.set_enabled(name, 1)
		fixture = seed()
		frappe.set_user(fixture.reader)
		self.assertRaises(frappe.PermissionError, api.set_dashboard_restrictions, name, locks, "0")
		frappe.set_user("Administrator")
		frappe.get_doc("User", fixture.reader).add_roles("Workspace Manager")
		frappe.set_user(fixture.reader)
		self.assertNotIn("System Manager", frappe.get_roles())
		doc = frappe.get_doc("Workspace", name)
		run_onload(doc)
		settings = doc.get_onload()["dinext_dashboard_restrictions"]
		self.assertEqual(settings["values"], locks)
		has_permission = frappe.has_permission

		def read_only(doctype, *args, **kwargs):
			if doctype == "Workspace" and args[:1] == ("write",):
				return False
			return has_permission(doctype, *args, **kwargs)

		with patch.object(frappe, "has_permission", side_effect=read_only):
			self.assertRaises(
				frappe.PermissionError, api.set_dashboard_restrictions, name, locks, settings["revision"]
			)
		locks["lock_add"] = 0
		self.assertEqual(api.set_dashboard_restrictions(name, locks, settings["revision"])["values"], locks)
		self.assertRaises(frappe.PermissionError, api.export_dashboard, name)
		shared = api.get_dashboard(name, shared=1)
		self.assertFalse(any(shared["restrictions"].values()))
		api.save_layout(name, shared["revision"], {"user-added": {"kind": "header", "w": 6}}, shared=1)
		personal = api.get_dashboard(name)
		self.assertEqual(personal["restrictions"], locks)
		self.assertEqual(widget(personal, "user-added")["w"], 6)

	def test_native_opt_in_copy_and_reset(self):
		doc = frappe.get_doc(
			doctype="Workspace",
			title=self.tag,
			label=self.tag,
			public=1,
			content=json.dumps([{"type": "header", "id": "a", "data": {"text": "Native", "col": 12}}]),
		).insert(ignore_permissions=True)
		self.assertRaises(frappe.PermissionError, api.get_dashboard, doc.name)
		api.set_enabled(doc.name, 1)
		original = api.get_dashboard(doc.name)
		self.assertTrue(set(BUILTINS).issubset(original["types"]))
		key = original["widgets"][0]["id"]
		api.save_layout(
			doc.name,
			original["revision"],
			{key: {"title": "Custom", "x": 1, "w": 7, "h": 5, "auto_height": True}},
		)
		self.assertRaises(frappe.TimestampMismatchError, api.save_layout, doc.name, original["revision"], {})
		personal = api.get_dashboard(doc.name)
		self.assertEqual(widget(personal, key)["title"], "Custom")
		self.assertEqual(widget(api.get_dashboard(doc.name, shared=1), key)["title"], "Native")
		source_options = api.get_catalog(doc.name, source=doc.name)
		self.assertEqual(source_options[0]["definition"], {"source": doc.name, "ref": key})
		self.assertNotIn("data", source_options[0])
		copy = api.create_dashboard(self.tag + " Copy", source=doc.name)
		name = copy["title"] + "-Administrator"
		copied = widget(api.get_dashboard(name), key)
		self.assertEqual((copied["title"], copied["h"], copied["auto_height"]), ("Custom", 5, True))
		self.assertRaises(
			frappe.PermissionError, api.save_preset, doc.name, "Invalid preset", {"kind": "header", "auto_height": False}
		)
		draft = api.get_dashboard(doc.name, patch={key: {"reset": True, "accent": "blue"}})
		self.assertEqual(widget(draft, key)["title"], "Native")
		self.assertEqual(widget(draft, key)["accent"], "blue")
		api.save_layout(doc.name, personal["revision"], {}, reset=1)
		reset = widget(api.get_dashboard(doc.name), key)
		self.assertEqual(reset["title"], "Native")
		self.assertNotIn("auto_height", reset)
		api.set_enabled(doc.name, 0)
		self.assertRaises(frappe.PermissionError, api.get_dashboard, doc.name)
		self.assertEqual(frappe.get_doc("Workspace", doc.name).content, doc.content)
		renamed = frappe.rename_doc("Workspace", doc.name, self.tag + " Renamed", force=True)
		self.assertEqual(widget(api.get_dashboard(name), key)["source"], renamed)
		self.assertTrue(layouts.get_layout(renamed, layouts.PUBLIC))
		frappe.delete_doc("Workspace", name)
		self.assertFalse(layouts.get_layout(name, layouts.PUBLIC))

	def test_shared_and_preset_updates_are_sparse(self):
		api.create_dashboard(self.tag, public=1)
		key = api.save_preset(
			self.tag, "Preset", {"kind": "header", "title": "Initial", "accent": "red"}, public=1
		)
		base = api.get_dashboard(self.tag, shared=1)
		api.save_layout(
			self.tag, base["revision"], {"user-a": {"preset": key}, "user-b": {"kind": "spacer"}}, shared=1
		)
		page = api.get_dashboard(self.tag)
		api.save_layout(
			self.tag, page["revision"], {"user-a": {"accent": "green"}, "user-b": {"removed": True}}
		)
		revision = str(frappe.db.get_value(layouts.PRESET, key, "modified"))
		api.save_preset(
			self.tag,
			"Updated",
			{"kind": "header", "title": "Next", "accent": "blue"},
			public=1,
			preset=key,
			revision=revision,
		)
		base = api.get_dashboard(self.tag, shared=1)
		api.save_layout(
			self.tag, base["revision"], {"user-a": {"w": 8}, "user-c": {"kind": "header"}}, shared=1
		)
		mine = api.get_dashboard(self.tag)
		self.assertEqual([row["id"] for row in mine["widgets"]], ["user-a", "user-c"])
		row = widget(mine, "user-a")
		self.assertEqual((row["title"], row["accent"], row["w"]), ("Next", "green", 8))
		api.save_layout(self.tag, mine["revision"], {"user-a": None})
		self.assertEqual(widget(api.get_dashboard(self.tag), "user-a")["accent"], "blue")

	def test_providers_apply_in_order_and_withdraw_without_data_loss(self):
		provider = Registry(
			pages={
				self.tag: {
					"workspace": {},
					"widgets": [{"id": "demo", "kind": "example.test"}, {"id": "old", "kind": "header"}],
				}
			},
			types={"example.test": {"label": "Demo", "asset": "example.js"}},
			patches=[
				{"page": self.tag, "action": "remove", "id": "old"},
				{"page": self.tag, "action": "move", "id": "demo", "values": {"x": 2}},
				{"page": self.tag, "action": "update", "id": "demo", "values": {"title": "Changed"}},
				{"page": self.tag, "action": "add", "id": "new", "values": {"kind": "header"}},
			],
		)
		with patch("dinext_common.dinext_dashboard.registry.registry", return_value=provider):
			provision()
			provision()
		with patch("dinext_common.dinext_dashboard.composition.registry", return_value=provider):
			page = api.get_dashboard(self.tag)
			self.assertEqual([row["id"] for row in page["widgets"]], ["demo", "new"])
			row = widget(page, "demo")
			self.assertEqual((row["x"], row["title"]), (2, "Changed"))
			api.save_layout(self.tag, page["revision"], {"demo": {"w": 4}})
			provider.types.clear()
			self.assertEqual([row["id"] for row in api.get_dashboard(self.tag)["widgets"]], ["new"])
			self.assertEqual(
				layouts.changes(layouts.get_layout(self.tag, "Administrator")), {"demo": {"w": 4}}
			)

	def test_deny_raw_payloads_and_untrusted_sources(self):
		for invalid in ({"data": {}}, {"script": "bad"}, {"accent": "url()"}, {"w": 0}, {"title": "<b>"}):
			self.assertRaises(frappe.PermissionError, layouts.validate, invalid)
		self.assertRaises(frappe.PermissionError, filters, '[["name","expression","1"]]', "User")
		self.assertRaises(
			frappe.PermissionError,
			api.preview_widget,
			"Dinext",
			{"kind": "navigation", "target_type": "URL", "target": "javascript:bad()"},
		)
		self.assertRaises(
			frappe.PermissionError,
			api.preview_widget,
			"Dinext",
			{"source": "not a Workspace", "ref": "recent"},
		)

	def test_private_pages_and_role_revocation(self):
		fixture = seed()
		frappe.set_user(fixture.reader)
		page = api.get_dashboard(fixture.catalog)
		card = next(row for row in page["widgets"] if row["title"] == "Workspace card")
		self.assertFalse(page["manage"])
		self.assertRaises(frappe.PermissionError, api.set_enabled, fixture.catalog, 0)
		self.assertRaises(frappe.PermissionError, api.get_dashboard, fixture.catalog, shared=1)
		self.assertRaises(
			frappe.PermissionError, api.save_preset, fixture.catalog, "Shared", {"kind": "spacer"}, public=1
		)
		preset = api.save_preset(fixture.catalog, self.tag, {"ref": card["ref"], "source": fixture.catalog})
		api.create_dashboard(self.tag)
		personal = self.tag + "-" + fixture.reader
		self.assertTrue(api.get_dashboard(personal)["manage"])
		api.set_enabled(personal, 0)
		self.assertRaises(frappe.PermissionError, api.get_dashboard, personal)
		api.set_enabled(personal, 1)
		api.save_layout(
			personal, api.get_dashboard(personal)["revision"], {"user-test": {"preset": preset, "parent": ""}}
		)
		self.assertTrue(api.get_dashboard(personal)["widgets"])
		frappe.set_user("Administrator")
		base = api.get_dashboard(fixture.catalog, shared=1)
		api.save_layout(
			fixture.catalog,
			base["revision"],
			{
				"user-links": {
					"kind": "card",
					"links": f"URL|https://example.test/allowed|Allowed\nWorkspace|{fixture.workspace}|Restricted",
				},
			},
			shared=1,
		)
		frappe.set_user(fixture.other)
		links = api.get_dashboard(fixture.catalog)["widgets"]
		self.assertIn("Allowed", json.dumps(links))
		self.assertNotIn("Restricted", json.dumps(links))
		self.assertRaises(frappe.PermissionError, api.get_dashboard, personal)
		self.assertRaises(frappe.PermissionError, api.preview_widget, fixture.catalog, {"preset": preset})
		frappe.set_user(fixture.reader)
		revoke(fixture.tag)
		self.assertFalse(api.get_dashboard(personal)["widgets"])
		frappe.set_user("Administrator")
		layouts.cleanup_user(frappe.get_doc("User", fixture.reader))
		self.assertFalse(frappe.db.exists(layouts.PRESET, preset))
		self.assertTrue(layouts.get_layout(fixture.catalog, layouts.PUBLIC))

	def test_one_click_snapshot_keeps_repeated_shortcuts_and_order(self):
		block = {"type": "shortcut", "data": {"shortcut_name": "Tasks", "col": 4}}
		heading = {"type": "header", "data": {"text": "Original", "col": 12}}
		doc = frappe.get_doc(
			doctype="Workspace",
			title=self.tag,
			label=self.tag,
			public=1,
			content=json.dumps([block, heading, block]),
			shortcuts=[{"label": "Tasks", "type": "DocType", "link_to": "User", "doc_view": "List"}],
		).insert(ignore_permissions=True)
		api.set_enabled(doc.name, 1)
		rows = api.get_dashboard(doc.name)["widgets"]
		self.assertEqual([row["w"] for row in rows], [4, 12, 4])
		self.assertEqual(len({row["id"] for row in rows}), 3)
		doc.content = "[]"
		doc.set("shortcuts", [])
		doc.save()
		api.set_enabled(doc.name, 0)
		api.set_enabled(doc.name, 1)
		after = api.get_dashboard(doc.name)["widgets"]
		self.assertEqual([w["id"] for w in after], [w["id"] for w in rows])
		self.assertEqual(after[0]["data"]["link_to"], "User")
		self.assertEqual(after[1]["title"], "Original")
		self.assertEqual(doc.reload().content, "[]")

	def test_unknown_block_aborts_activation(self):
		doc = frappe.get_doc(
			doctype="Workspace",
			title=self.tag,
			label=self.tag,
			public=1,
			content=json.dumps([{"type": "spacer", "data": {}}, {"type": "custom.example", "data": {}}]),
		).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "custom.example"):
			api.set_enabled(doc.name, 1)
		self.assertIsNone(layouts.get_layout(doc.name, layouts.PUBLIC))

	def test_workspace_manager_without_reports_can_use_the_number_card_catalog(self):
		from frappe.desk.doctype.number_card import number_card

		from dinext_common.dinext_dashboard.providers.records import Records

		fixture = seed()
		frappe.get_doc("User", fixture.reader).add_roles("Desk User", "Workspace Manager")
		card = frappe.get_doc(
			doctype="Number Card",
			label=self.tag,
			type="Document Type",
			document_type="Workspace",
			function="Count",
			is_public=1,
			is_standard=0,
		).insert(ignore_permissions=True)
		frappe.set_user(fixture.reader)
		with patch.object(number_card, "get_allowed_report_names", return_value=set()):
			names = Records().get("number_card")
			self.assertIn(card.name, names)
			self.assertFalse(frappe.db.exists("Number Card", {"name": ["in", list(names)], "type": "Report"}))

	def test_catalog_discovers_unplaced_and_native_variants(self):
		card = frappe.get_doc(
			doctype="Number Card",
			label=self.tag,
			type="Document Type",
			document_type="User",
			function="Count",
			is_public=0,
			is_standard=0,
		).insert(ignore_permissions=True)
		doc = frappe.get_doc(
			doctype="Workspace",
			title=self.tag,
			label=self.tag,
			public=1,
			content=json.dumps([{"type": "shortcut", "data": {"shortcut_name": self.tag}}]),
			shortcuts=[{"label": self.tag, "type": "DocType", "link_to": "User", "doc_view": "List"}],
		).insert(ignore_permissions=True)
		rows = api.get_catalog("Dinext")
		definitions = [item["definition"] for item in rows if item["kind"] == "number_card"]
		definition = {"kind": "number_card", "target": card.name}
		self.assertIn(definition, definitions)
		self.assertEqual(definitions.count(definition), 1)
		initial = api.get_dashboard("Dinext", include_records=1)
		self.assertIn(definition, [item["definition"] for item in initial["records"]])
		remaining = api.get_catalog("Dinext", include_records=0)
		self.assertEqual(initial["records"] + remaining, rows)
		self.assertTrue(any(item["definition"].get("source") == doc.name for item in rows))
		preview = api.preview_widget("Dinext", definition)
		self.assertEqual(preview["data"]["number_card_name"], card.name)
		self.assertNotIn("source_settings", preview)
		preview = api.preview_widget("Dinext", definition, include_source_settings=1)
		self.assertEqual(preview["source_settings"]["record"], {"doctype": "Number Card", "name": card.name})
		frappe.db.set_value("Number Card", card.name, "owner", "Guest")
		self.assertNotIn(definition, [row["definition"] for row in api.get_catalog("Dinext")])
		with self.assertRaises(frappe.PermissionError):
			api.preview_widget("Dinext", definition, include_source_settings=1)

	def test_all_native_types_survive_conversion_and_source_changes(self):
		number = frappe.get_doc(
			doctype="Number Card",
			label=self.tag,
			type="Document Type",
			document_type="User",
			function="Count",
			is_public=1,
			is_standard=0,
		).insert(ignore_permissions=True)
		chart = frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name=self.tag,
			chart_type="Count",
			based_on="creation",
			document_type="User",
			filters_json="[]",
			is_public=1,
			is_standard=0,
		).insert(ignore_permissions=True)
		custom = frappe.get_doc(
			doctype="Custom HTML Block",
			name=self.tag,
			html="<p>Test</p>",
			private=0,
		).insert(ignore_permissions=True)
		step = frappe.get_doc(
			doctype="Onboarding Step",
			name=self.tag,
			title="Example",
			action="Go to Page",
			path="app",
		).insert(ignore_permissions=True)
		# Avoid exporting a test Module Onboarding into a developer-mode app.
		onboarding = frappe.get_doc(
			doctype="Module Onboarding",
			name=self.tag,
			module="Desk",
			title=self.tag,
			subtitle="Test",
			success_message="Done",
			documentation_url="https://example.test",
			steps=[{"step": step.name}],
			allow_roles=[{"role": "System Manager"}],
		)
		onboarding.db_insert()
		for child in onboarding.get_all_children():
			child.db_insert()
		types = [
			"header",
			"paragraph",
			"shortcut",
			"card",
			"quick_list",
			"spacer",
			"number_card",
			"chart",
			"custom_block",
			"onboarding",
		]
		blocks = [{"type": kind, "data": {kind + "_name": self.tag}} for kind in types]
		blocks[0]["data"] = {"text": "<b>Title</b>", "col": 12}
		blocks[1]["data"] = {"text": "Body"}
		blocks[5]["data"] = {}
		query = json.dumps([["User", "enabled", "=", 1]])
		page = frappe.get_doc(
			doctype="Workspace",
			title=self.tag,
			label=self.tag,
			public=1,
			content=json.dumps(blocks),
			hide_custom=1,
			number_cards=[{"label": self.tag, "number_card_name": number.name}],
			charts=[{"label": self.tag, "chart_name": chart.name}],
			custom_blocks=[{"label": self.tag, "custom_block_name": custom.name}],
			links=[
				{"label": self.tag, "type": "Card Break"},
				{"label": "Users", "type": "Link", "link_type": "DocType", "link_to": "User"},
			],
			quick_lists=[{"label": self.tag, "document_type": "User", "quick_list_filter": query}],
			shortcuts=[
				{
					"label": self.tag,
					"type": "DocType",
					"link_to": "User",
					"color": "Blue",
					"stats_filter": query,
				}
			],
		).insert(ignore_permissions=True)
		with patch.object(frappe.get_cached_doc("System Settings"), "enable_onboarding", 1):
			api.set_enabled(page.name, 1)
			shared = api.get_dashboard(page.name, shared=1)
			api.save_layout(
				page.name, shared["revision"], {shared["widgets"][0]["id"]: {"accent": "blue"}}, shared=1
			)
			page.content = "[]"
			page.save()
			frappe.db.set_value("Number Card", number.name, {"owner": "Guest", "is_public": 0})
			restricted = api.get_dashboard(page.name, include_source_settings=1)["widgets"]
			self.assertNotIn("number_card", [item["kind"] for item in restricted])
			frappe.db.set_value("Number Card", number.name, {"owner": "Administrator", "is_public": 1})
			self.assertFalse(any("source_settings" in row for row in api.get_dashboard(page.name)["widgets"]))
			rows = api.get_dashboard(page.name, include_source_settings=1)["widgets"]
		self.assertEqual([w["kind"] for w in rows], types)
		self.assertEqual(rows[0]["accent"], "blue")
		self.assertEqual(rows[0]["data"]["text"], "<b>Title</b>")
		self.assertEqual(rows[2]["data"]["stats_filter"], query)
		self.assertEqual(rows[2]["data"]["color"], "Blue")
		self.assertEqual(rows[3]["data"]["links"][0]["link_to"], "User")
		self.assertEqual(rows[4]["data"]["quick_list_filter"], query)
		self.assertEqual(rows[6]["data"]["number_card_name"], number.name)
		self.assertEqual(rows[7]["data"]["chart_name"], chart.name)
		self.assertEqual(rows[8]["data"]["custom_block_name"], custom.name)
		self.assertEqual(rows[9]["data"]["items"][0]["name"], step.name)
		self.assertEqual(rows[0]["source_settings"], {"text": "Title"})
		self.assertEqual(rows[1]["source_settings"], {"text": "Body"})
		field_label = frappe.get_meta("User").get_translated_label("enabled")
		user_source = {"target_type": "DocType", "target": "User", "filters": [[field_label, "=", 1]]}
		self.assertEqual(rows[2]["source_settings"], {**user_source, "view": "List"})
		self.assertEqual(rows[3]["source_settings"]["links"][0]["target"], "User")
		self.assertEqual(rows[4]["source_settings"], user_source)
		for row, doc in zip(rows[6:], (number, chart, custom, onboarding), strict=True):
			self.assertEqual(row["source_settings"]["record"], {"doctype": doc.doctype, "name": doc.name})

		# Whether onboarding is visible today must not affect the saved configuration.
		with patch.object(frappe.get_cached_doc("System Settings"), "enable_onboarding", 0):
			file = api.export_dashboard(page.name)
			self.assertEqual(
				{d["doctype"] for d in file["dependencies"]},
				{"Number Card", "Dashboard Chart", "Custom HTML Block", "Module Onboarding"},
			)
			raw = json.dumps(file)
			title = self.tag + " Copy"
			preview = api.preview_dashboard_import(page.name, raw, title=title)
			self.assertTrue(preview["ready"], preview)
			api.import_dashboard(page.name, raw, preview["revision"], title=title)
		with patch.object(frappe.get_cached_doc("System Settings"), "enable_onboarding", 1):
			copied = api.get_dashboard(title)["widgets"]
			self.assertEqual([w["kind"] for w in copied], types)
			self.assertEqual(copied[0]["accent"], "blue")
			self.assertEqual(copied[2]["data"]["stats_filter"], query)
			self.assertEqual(copied[4]["data"]["quick_list_filter"], query)

	def test_current_source_follows_preset_updates_and_personal_overrides(self):
		api.create_dashboard(self.tag, public=1)
		definition = {"kind": "shortcut", "target_type": "DocType", "target": "User", "view": "List"}
		preset = api.save_preset(self.tag, self.tag, definition, public=1)
		shared = api.get_dashboard(self.tag, shared=1)
		api.save_layout(self.tag, shared["revision"], {"user-shortcut": {"preset": preset}}, shared=1)
		page = api.get_dashboard(self.tag, include_source_settings=1)
		self.assertEqual(widget(page, "user-shortcut")["source_settings"]["target"], "User")
		api.save_layout(self.tag, page["revision"], {"user-shortcut": {"accent": "green"}})
		api.save_preset(
			self.tag,
			self.tag,
			{**definition, "target": "Workspace", "filters": '[["public", "=", 1]]'},
			public=1,
			preset=preset,
			revision=str(frappe.db.get_value(layouts.PRESET, preset, "modified")),
		)
		page = api.get_dashboard(self.tag, include_source_settings=1)
		row = widget(page, "user-shortcut")
		label = frappe.get_meta("Workspace").get_translated_label("public")
		self.assertEqual(row["source_settings"]["target"], "Workspace")
		self.assertEqual(row["source_settings"]["filters"], [[label, "=", 1]])
		personal = layouts.get_layout(self.tag, frappe.session.user)
		self.assertEqual(layouts.changes(personal), {"user-shortcut": {"accent": "green"}})
		draft = api.get_dashboard(
			self.tag, patch={"user-shortcut": {"target": "ToDo", "filters": "[]"}}, include_source_settings=1
		)
		self.assertEqual(widget(draft, "user-shortcut")["source_settings"]["target"], "ToDo")
		self.assertEqual(widget(draft, "user-shortcut")["source_settings"]["filters"], [])

	def test_current_source_requires_permission_to_open_its_record(self):
		card = frappe.get_doc(
			doctype="Number Card",
			label=self.tag,
			type="Document Type",
			document_type="User",
			function="Count",
		).insert(ignore_permissions=True)
		row = {"kind": "number_card", "target": card.name}
		with patch.object(frappe, "has_permission", return_value=False) as has_permission:
			self.assertEqual(describe_source(row, {}), {"target_type": "Number Card"})
			has_permission.assert_called_once_with(
				"Number Card", "read", doc=frappe.get_cached_doc(card.doctype, card.name)
			)
		frappe.delete_doc(card.doctype, card.name)
		self.assertEqual(describe_source(row, {}), {"target_type": "Number Card"})

	def test_existing_opt_in_is_upgraded_once_with_both_layers(self):
		doc = frappe.get_doc(
			doctype="Workspace",
			title=self.tag,
			label=self.tag,
			public=1,
			content=json.dumps([{"type": "header", "id": "legacy", "data": {"text": "Before"}}]),
		).insert(ignore_permissions=True)
		layouts.write(doc.name, layouts.PUBLIC, {})
		key = api.get_dashboard(doc.name)["widgets"][0]["id"]
		layouts.write(doc.name, layouts.PUBLIC, {key: {"description": "Shared"}})
		layouts.write(doc.name, frappe.session.user, {key: {"accent": "green"}})
		migration.upgrade_layouts()
		doc.content = "[]"
		doc.save()
		migration.upgrade_layouts()
		row = widget(api.get_dashboard(doc.name), key)
		self.assertEqual((row["title"], row["description"], row["accent"]), ("Before", "Shared", "green"))

	def test_application_hook_adds_convertible_type_preset_page_and_patch(self):
		get_hooks = frappe.get_hooks

		def hooks(hook=None, *args, **kwargs):
			result = get_hooks(hook, *args, **kwargs)
			return [*result, __name__ + ".demo_provider"] if hook == "dinext_dashboard_providers" else result

		page = frappe.get_doc(
			doctype="Workspace",
			title=self.tag,
			label=self.tag,
			public=1,
			content=json.dumps([{"type": "example_block", "data": {"text": "Demo"}}]),
		).insert(ignore_permissions=True)
		with patch.object(frappe, "get_hooks", hooks), patch.dict(frappe.conf, {"developer_mode": 0}):
			provision()
			api.set_enabled(page.name, 1)
			row = api.get_dashboard(page.name)["widgets"][0]
			self.assertEqual((row["kind"], row["title"]), ("demo.widget", "Demo"))
			self.assertEqual(widget(api.get_dashboard("Dashboard provider test"), "demo")["accent"], "blue")
			self.assertTrue(any(item["title"] == "Demo choice" for item in api.get_catalog(page.name)))
		self.assertEqual(api.get_dashboard(page.name)["widgets"], [])


def demo_provider():
	return {
		"types": {
			"demo.widget": {
				"label": "Demo",
				"workspace_block": "example_block",
				"convert": __name__ + ".demo_convert",
				"catalog": __name__ + ".demo_choices",
			}
		},
		"presets": {"demo.preset": {"title": "Demo preset", "definition": {"kind": "demo.widget"}}},
		"pages": {
			"Dashboard provider test": {"workspace": {}, "widgets": [{"id": "demo", "preset": "demo.preset"}]}
		},
		"patches": [
			{
				"action": "update",
				"page": "Dashboard provider test",
				"id": "demo",
				"values": {"accent": "blue"},
			}
		],
	}


def demo_convert(workspace, block):
	return {"title": block["data"]["text"]}


def demo_choices(workspace):
	return [{"title": "Demo choice", "definition": {"title": "Demo"}}]
