"""Exercise the RPC contract as Desk users, without replacing the shared Workspace catalog."""

import json
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.dinext_dashboard import api, layouts, migration
from dinext_common.dinext_dashboard.providers.widgets import filters
from dinext_common.dinext_dashboard.registry import BUILTINS, Registry, provision
from dinext_common.tests.workspace_hub_access_ui import revoke, seed


def widget(page, key):
	return next(row for row in page["widgets"] if row["id"] == key)


class TestDashboard(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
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
		api.save_layout(doc.name, original["revision"], {key: {"title": "Custom", "x": 1, "w": 7}})
		self.assertRaises(frappe.TimestampMismatchError, api.save_layout, doc.name, original["revision"], {})
		personal = api.get_dashboard(doc.name)
		self.assertEqual(widget(personal, key)["title"], "Custom")
		self.assertEqual(widget(api.get_dashboard(doc.name, shared=1), key)["title"], "Native")
		source_options = api.get_catalog(doc.name, source=doc.name)
		self.assertEqual(source_options[0]["definition"], {"source": doc.name, "ref": key})
		self.assertNotIn("data", source_options[0])
		copy = api.create_dashboard(self.tag + " Copy", source=doc.name)
		name = copy["title"] + "-Administrator"
		self.assertEqual(widget(api.get_dashboard(name), key)["title"], "Custom")
		draft = api.get_dashboard(doc.name, patch={key: {"reset": True, "accent": "blue"}})
		self.assertEqual(widget(draft, key)["title"], "Native")
		self.assertEqual(widget(draft, key)["accent"], "blue")
		api.save_layout(doc.name, personal["revision"], {}, reset=1)
		self.assertEqual(widget(api.get_dashboard(doc.name), key)["title"], "Native")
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
