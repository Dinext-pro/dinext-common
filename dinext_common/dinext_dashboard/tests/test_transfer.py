"""Exercise files as untrusted input, including imports between independently configured sites."""

import json
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.dinext_dashboard import api, layouts
from dinext_common.dinext_dashboard.providers.workspace import stable


class TestTransfer(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.name = "Transfer " + uuid4().hex[:10]
		self.target = self.name + " Copy"

	def preview(self, package, **options):
		return api.preview_dashboard_import(self.name, json.dumps(package), title=self.target, **options)

	def apply(self, package, preview, **options):
		return api.import_dashboard(
			self.name, json.dumps(package), preview["revision"], title=self.target, **options
		)

	def save(self, changes, shared=1):
		page = api.get_dashboard(self.name, shared=shared)
		api.save_layout(self.name, page["revision"], changes, shared=shared)

	def test_system_manager_required_before_reading_input(self):
		with patch("frappe.get_roles", return_value=["Workspace Manager", "Desk User"]):
			for method, args in [
				(api.export_dashboard, ("Dinext",)),
				(api.preview_dashboard_import, ("Dinext", "bad file")),
				(api.import_dashboard, ("Dinext", "bad file", "")),
			]:
				self.assertRaises(frappe.PermissionError, method, *args)

	def test_shared_layout_linked_preset_and_missing_card(self):
		api.create_dashboard(self.name, public=1)
		card = frappe.get_doc(
			doctype="Number Card",
			label=self.name,
			type="Document Type",
			document_type="User",
			function="Count",
			is_public=1,
			is_standard=0,
		).insert()
		preset = api.save_preset(
			self.name,
			self.name,
			{"kind": "number_card", "target": card.name},
			public=1,
			roles=["System Manager"],
		)
		self.save({"user-1": {"preset": preset, "x": 2, "w": 5, "accent": "blue", "h": 7, "auto_height": True}})
		self.save({"user-1": {"title": "PERSONAL ONLY"}}, shared=0)
		file = api.export_dashboard(self.name)
		self.assertNotIn("PERSONAL ONLY", json.dumps(file))
		self.assertEqual({d["doctype"] for d in file["dependencies"]}, {layouts.PRESET, "Number Card"})
		frappe.delete_doc(layouts.PRESET, preset, ignore_permissions=True)
		frappe.delete_doc("Number Card", card.name)
		preview = self.preview(file)
		self.assertTrue(preview["ready"], preview)
		self.assertFalse(frappe.db.exists("Number Card", card.name))
		self.assertFalse(frappe.db.exists("Workspace", self.target))
		with patch.object(layouts, "write", side_effect=frappe.ValidationError):
			self.assertRaises(frappe.ValidationError, self.apply, file, preview)
		self.assertFalse(frappe.db.exists("Workspace", self.target))
		self.assertFalse(frappe.db.exists("Number Card", card.name))
		self.assertFalse(frappe.db.exists(layouts.PRESET, preset))
		self.apply(file, preview)
		row = api.get_dashboard(self.target)["widgets"][0]
		self.assertEqual((row["preset"], row["w"], row["accent"]), (preset, 5, "blue"))
		self.assertEqual((row["auto_height"], row["h"]), (True, 7))
		self.assertEqual(row["data"]["number_card_name"], card.name)
		self.assertEqual(frappe.get_doc(layouts.PRESET, preset).roles[0].role, "System Manager")
		self.assertFalse(self.preview(file)["ready"])
		self.assertEqual(api.get_dashboard(self.name)["widgets"][0]["title"], "PERSONAL ONLY")

	def test_native_copy_and_explicit_replacement(self):
		doc = frappe.get_doc(
			doctype="Workspace",
			title=self.name,
			label=self.name,
			public=1,
			roles=[{"role": "System Manager"}],
			content=json.dumps([{"type": "shortcut", "data": {"shortcut_name": "Accounts", "col": 6}}]),
			shortcuts=[{"type": "DocType", "label": "Accounts", "link_to": "User", "doc_view": "List"}],
		).insert()
		api.set_enabled(doc.name, 1)
		key = api.get_dashboard(doc.name)["widgets"][0]["id"]
		self.save({key: {"border": "accent"}})
		locks = {"lock_layout": 1, "lock_add": 0, "lock_remove": 1}
		revision = str(layouts.get_layout(self.name, layouts.PUBLIC).modified)
		api.set_dashboard_restrictions(self.name, locks, revision)
		file = api.export_dashboard(self.name)
		self.apply(file, self.preview(file))
		self.assertFalse(layouts.get_layout(self.target, layouts.PUBLIC).lock_layout)
		row = api.get_dashboard(self.target)["widgets"][0]
		self.assertEqual((row["border"], row["data"]["link_to"], row["w"]), ("accent", "User", 6))
		self.assertEqual(frappe.get_doc("Workspace", self.target).roles[0].role, "System Manager")
		self.save({key: {"title": "Personal"}}, shared=0)
		preview = self.preview(file, replace=1)
		self.assertRaises(frappe.ValidationError, self.apply, file, preview, replace=1)
		self.save({key: {"border": "none"}})
		self.assertRaises(frappe.TimestampMismatchError, self.apply, file, preview, replace=1, confirm=1)
		self.apply(file, self.preview(file, replace=1), replace=1, confirm=1)
		row = api.get_dashboard(self.name)["widgets"][0]
		self.assertEqual((row["title"], row["border"]), ("Personal", "accent"))
		self.assertTrue(layouts.get_layout(self.name, layouts.PUBLIC).lock_layout)
		self.assertEqual(frappe.get_doc("Workspace", doc.name).content, doc.content)

	def test_native_dependencies_follow_blocks_and_link_groups(self):
		api.create_dashboard(self.name, public=1)
		card = frappe.get_doc(
			doctype="Number Card",
			label=self.name,
			type="Document Type",
			document_type="User",
			function="Count",
			is_public=1,
			is_standard=0,
		).insert()
		snapshot = {
			"blocks": [
				{"type": "number_card", "data": {"number_card_name": "People"}},
				{"type": "card", "data": {"card_name": "Links"}},
			],
			"tables": {
				"number_cards": [
					{"label": "People", "number_card_name": card.name},
					{"label": "Old", "number_card_name": "Unused private card"},
				],
				"links": [
					{"type": "Card Break", "label": "Links"},
					{
						"type": "Link",
						"label": "Users",
						"link_type": "DocType",
						"link_to": "User",
						"dependencies": "Role",
					},
					{"type": "Card Break", "label": "Unused links"},
					{"type": "Link", "label": "Removed", "link_type": "DocType", "link_to": "Unused object"},
				],
			},
		}
		layouts.write(self.name, layouts.PUBLIC, {}, baseline=snapshot)
		file = api.export_dashboard(self.name)
		self.assertNotIn("Unused", json.dumps(file))
		self.assertIn({"doctype": "DocType", "name": "Role"}, file["requirements"])
		frappe.delete_doc("Number Card", card.name)
		self.apply(file, self.preview(file))
		rows = api.get_dashboard(self.target)["widgets"]
		self.assertEqual([item["kind"] for item in rows], ["number_card", "card"])
		self.assertEqual(rows[0]["data"]["number_card_name"], card.name)
		self.assertEqual(rows[1]["data"]["links"][0]["link_to"], "User")
		file["snapshot"]["tables"].pop("links")
		self.assertFalse(self.preview(file)["ready"])

	def test_invalid_files_and_missing_dependencies_do_not_write(self):
		api.create_dashboard(self.name, public=1)
		file = api.export_dashboard(self.name)
		for changes in [
			{"version": 99},
			{"widgets": {"__proto__": {"kind": "header"}}},
			{"dependencies": [{"doctype": "User", "name": "Administrator", "definition": {}}]},
			{"widgets": {"user-q": {"kind": "header", "data": {"method": "anything"}}}},
		]:
			with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
				self.preview({**file, **changes})
		file["widgets"] = {"user-x": {"kind": "custom_block", "target": self.name}}
		preview = self.preview(file)
		self.assertFalse(preview["ready"])
		self.assertRaises(frappe.ValidationError, self.apply, file, preview)
		self.assertFalse(frappe.db.exists("Workspace", self.target))

	def test_application_card_ids_are_matched_across_sites(self):
		self.name = "Dinext"
		file = api.export_dashboard(self.name)
		card = next(key for key in file["defaults"] if key.startswith("card-"))
		foreign = "card-remote-123"
		entry = file["defaults"].pop(card)
		file["defaults"][foreign] = {**entry, "ref": foreign}
		file["references"][stable(self.name, foreign)] = file["references"].pop(stable(self.name, card))
		file["widgets"] = {foreign: {"accent": "blue"}}
		self.apply(file, self.preview(file))
		imported = {row["id"]: row for row in api.get_dashboard(self.target)["widgets"]}
		self.assertEqual(imported[card]["accent"], "blue")
		self.assertNotIn(foreign, imported)

	def test_private_page_does_not_become_public(self):
		api.create_dashboard(self.name)
		self.name += "-Administrator"
		self.save({"user-1": {"kind": "header", "title": "My page"}})
		file = api.export_dashboard(self.name)
		self.assertFalse(file["workspace"]["public"])
		self.apply(file, self.preview(file))
		doc = frappe.get_doc("Workspace", self.target + "-Administrator")
		self.assertEqual(doc.for_user, "Administrator")
		self.assertFalse(doc.public)
		self.assertEqual(api.get_dashboard(doc.name)["widgets"][0]["title"], "My page")
		# A private page may reuse a public preset, but cannot publish a link to private content.
		preset = stable(self.name)
		file["snapshot"]["blocks"] = [{"id": "title", "type": "header", "data": {"text": "Private"}}]
		file["widgets"] = {"user-1": {"preset": preset}}
		file["dependencies"] = [
			{
				"doctype": layouts.PRESET,
				"name": preset,
				"definition": {
					"title": "Bad source",
					"public": True,
					"roles": [],
					"definition": {"source": self.name, "ref": "native-" + stable("title")},
				},
			}
		]
		self.assertRaises(frappe.PermissionError, self.preview, file)

	def test_dependency_selection_reuse_and_no_script_transfer(self):
		api.create_dashboard(self.name, public=1)
		chart = frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name=self.name,
			chart_type="Count",
			document_type="User",
			based_on="creation",
			is_public=1,
			filters_json="[]",
		).insert()
		block = frappe.get_doc(
			doctype="Custom HTML Block",
			name=self.name,
			html="<p>Example</p>",
			script="// installed locally",
			private=0,
		).insert(set_name=self.name)
		self.save(
			{
				"user-chart": {"kind": "chart", "target": chart.name},
				"user-block": {"kind": "custom_block", "target": block.name},
			}
		)
		file = api.export_dashboard(self.name)
		self.assertNotIn("installed locally", json.dumps(file))
		chart_entry = next(item for item in file["dependencies"] if item["doctype"] == "Dashboard Chart")
		chart_entry["definition"]["color"] = "#fafafa"
		preview = self.preview(file)
		self.assertIn("different", {d["state"] for d in preview["dependencies"]})
		frappe.delete_doc("Dashboard Chart", chart.name)
		values = chart_entry.pop("definition")
		self.assertFalse(self.preview(file)["ready"])
		chart_entry["definition"] = {**values, "source": "forbidden"}
		self.assertRaises(frappe.ValidationError, self.preview, file)
		chart_entry["definition"] = values
		self.apply(file, self.preview(file))
		self.assertEqual(frappe.db.get_value("Dashboard Chart", chart.name, "color"), "#fafafa")
		self.assertEqual(frappe.db.get_value("Custom HTML Block", block.name, "script"), block.script)
