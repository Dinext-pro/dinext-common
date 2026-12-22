"""Dashboard source registration, migration and access across shared and personal views."""

import json
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.dinext_dashboard import api, upgrade
from dinext_common.dinext_dashboard.providers.navigation import (
	card_id,
	configured,
	definitions,
	navigation_widgets,
)
from dinext_common.dinext_dashboard.registry import Registry, registry, standard_pages
from dinext_common.tests.workspace_hub_access_ui import grant_workspace_manager, seed


class TestSources(TestCase):
	def test_defaults_need_no_site_records(self):
		provider = standard_pages()
		self.assertEqual(set(provider["pages"]), {"Dinext", "Settings", "Information Security"})
		for name, source in provider["sources"].items():
			rows = definitions(name, [("example", source)])
			self.assertEqual(
				set(rows) & {"recent", "frequent"}, {"recent", "frequent"} if name == "Dinext" else set()
			)
			self.assertTrue(any(r["kind"] == "navigation" for r in rows.values()))
			self.assertTrue(all(r.get("parent") in rows for r in rows.values() if r["kind"] == "navigation"))
		self.assertFalse(any(c["target"] == "Мои проекты" for c in provider["sources"]["Dinext"]["items"]))

	def test_list_fallback_in_both_installation_orders(self):
		task = {"section": "Work", "document_type": "Task", "show_assigned": 1}
		a = ("base", {"lists": [task], "fallback": True})
		b = ("projects", {"lists": [{**task, "show_liked": 1, "show_quick_create": 1}]})
		self.assertEqual(definitions("A", [a, b]), definitions("A", [b, a]))
		rows = definitions("A", [a, b])
		self.assertEqual([r["kind"] for r in rows.values()], ["section", "create", "assigned", "liked"])
		self.assertEqual(len(next(r for r in rows.values() if r["kind"] == "assigned")["list_sources"]), 1)
		self.assertEqual(len(definitions("A", [a])), 2)

	def test_replaced_list_checks_current_sources_for_linked_widgets(self):
		registry = Registry(
			sources={
				"A": [
					(
						"example",
						{"lists": [{"section": "Work", "document_type": "Task", "show_assigned": True}]},
					)
				]
			}
		)
		rows = definitions("A", registry.sources["A"])
		key = next(k for k, row in rows.items() if row["kind"] == "assigned")
		entry = {"doctype": "Note", "filters": []}
		layout = frappe._dict(definition=json.dumps({"widgets": {key: {"list_sources": [entry]}}}))
		access = Mock()
		access.card_route.side_effect = lambda kind, dt: dt == "Note"
		sources = list(navigation_widgets(frappe._dict(name="A"), registry, access, layout))
		self.assertEqual(next(row for row in sources if row["id"] == key)["_inputs"], [entry])

	def test_conversion_preserves_custom_sources_and_sparse_edits(self):
		card = {
			"element_type": "DocType",
			"target": "Task",
			"section": "Work",
			"label": "Tasks",
			"icon": "task",
		}
		app = Registry(sources={"A": [("projects", {"items": [card], "recent": True})]})
		other = {**card, "name": "other", "target": "Note", "label": "Other", "section": "Extra"}
		page = {
			"roles": ["Auditor"],
			"show_recent_pages": 0,
			"items": [
				other,
				{**card, "source_app": "projects", "name": "random", "label": "Ours", "enabled": 0},
			],
			"sections": [{"section": "Extra", "card_columns": 6, "list_limit": 7}],
			"lists": [
				{
					"section": "Extra",
					"document_type": "Note",
					"show_liked": 1,
					"list_filter": '[["Note","public","=",1]]',
				}
			],
		}
		data, aliases = upgrade.convert("A", page, app, {"Desk User"})
		key = card_id("A", card)
		self.assertEqual(aliases["card-random"], key)
		self.assertEqual(data["widgets"][key], {"title": "Ours", "disabled": True})
		self.assertEqual(data["roles"], ["Auditor"])
		card["icon"] = "new-icon"
		result = configured("A", app, frappe._dict(definition=json.dumps({"navigation": data})))
		self.assertEqual(result[key]["icon"], "new-icon")
		self.assertEqual(result[aliases["card-other"]]["target"], "Note")
		self.assertTrue(result["recent"]["disabled"])
		liked = next(w for w in result.values() if w["kind"] == "liked")
		self.assertEqual(liked["limit"], 7)
		self.assertEqual(liked["list_sources"][0]["filters"], [["Note", "public", "=", 1]])
		self.assertEqual(result[liked["parent"]]["columns"], 6)
		saved = {"card-random": {"accent": "blue"}, "user-copy": {"ref": "card-random", "source": "A"}}
		new = upgrade.remap(saved, "A", {"A": aliases})
		self.assertEqual(new[key]["accent"], "blue")
		self.assertEqual(new["user-copy"]["ref"], key)
		self.assertEqual(upgrade.remap(new, "A", {"A": aliases}), new)


class TestSharedSources(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		self.addCleanup(frappe.set_user, "Administrator")
		self.fixture = seed()
		self.page = self.fixture.catalog

	def save(self, patch):
		current = api.get_dashboard(self.page, shared=1)
		api.save_layout(self.page, current["revision"], patch, shared=1)

	def test_default_gap_compaction_preserves_saved_arrangements(self):
		providers = registry()
		providers.pages[self.page] = {"compact_default_gaps": True}
		with patch("dinext_common.dinext_dashboard.composition.registry", return_value=providers):
			self.save({"user-heading": {"kind": "header", "title": "Heading"}})
			self.assertTrue(api.get_dashboard(self.page)["compact_default_gaps"])
			current = api.get_dashboard(self.page)
			draft = api.get_dashboard(self.page, patch={"user-heading": {"x": 1}})
			self.assertFalse(draft["compact_default_gaps"])
			api.save_layout(self.page, current["revision"], {"user-heading": {"y": 5}})
			self.assertFalse(api.get_dashboard(self.page)["compact_default_gaps"])
			self.save({"user-heading": {"y": 3}})
			self.assertFalse(api.get_dashboard(self.page, reset=1)["compact_default_gaps"])

	def test_section_spacing_inherits_and_resets_only_the_selected_field(self):
		self.save({
			"user-group": {"kind": "section", "title": "Group", "spacing": "compact", "columns": 5},
			"user-child": {"kind": "header", "parent": "user-group", "title": "Child", "x": 4, "w": 1},
		})
		frappe.set_user(self.fixture.reader)

		def update(**values):
			page = api.get_dashboard(self.page)
			api.save_layout(self.page, page["revision"], {"user-group": values})
			widgets = {row["id"]: row for row in api.get_dashboard(self.page)["widgets"]}
			self.assertEqual((widgets["user-child"]["x"], widgets["user-child"]["w"]), (4, 1))
			return widgets["user-group"]

		group = update(spacing="spacious", columns=3, accent="blue")
		self.assertFalse(group["inherit_spacing"])
		self.assertEqual(group["spacing"], "spacious")
		group = update(spacing=None)
		self.assertTrue(group["inherit_spacing"])
		self.assertEqual((group["spacing"], group["accent"], group["columns"]), ("compact", "blue", 3))
		self.assertEqual(update(columns=5)["columns"], 5)
		for invalid in ({"user-child": {"spacing": "normal"}}, {"user-group": {"spacing": "12px"}}):
			self.assertRaises(frappe.PermissionError, api.get_dashboard, self.page, patch=invalid)

	def test_shared_editor_retains_geometry_without_restricted_content(self):
		grant_workspace_manager(self.fixture.tag)
		self.save({"user-restricted": {
			"kind": "paragraph", "title": "Restricted widget", "text": "Private fixture text",
			"x": 4, "y": 1, "w": 4, "h": 3, "roles": [self.fixture.role],
		}})
		frappe.set_user(self.fixture.other)
		shared = api.get_dashboard(self.page, shared=1, include_source_settings=1)
		row = next(item for item in shared["widgets"] if item["id"] == "user-restricted")
		self.assertTrue(row["unavailable"])
		self.assertEqual(row["x"], 4)
		self.assertEqual(row["settings"]["roles"], [self.fixture.role])
		self.assertNotIn("data", row)
		self.assertNotIn("Private fixture text", json.dumps(row))
		runtime = api.get_dashboard(self.page)
		self.assertNotIn("user-restricted", {item["id"] for item in runtime["widgets"]})
		self.assertIn({"parent": None, "x": 4, "y": 1, "w": 4, "h": 3}, runtime["vacancies"])

	def test_hidden_and_role_restricted_sources(self):
		card = next(
			w for w in api.get_dashboard(self.page, shared=1)["widgets"] if w["title"] == "External help"
		)
		key = card["id"]
		self.save({key: {"roles": [self.fixture.role]}})
		frappe.set_user(self.fixture.other)

		def check_hidden():
			self.assertNotIn(key, {w["id"] for w in api.get_dashboard(self.page)["widgets"]})
			self.assertNotIn(
				key, {w["definition"].get("ref") for w in api.get_catalog(self.page, source=self.page)}
			)
			self.assertRaises(
				frappe.PermissionError, api.preview_widget, self.page, {"ref": key, "source": self.page}
			)

		check_hidden()
		rev = api.get_dashboard(self.page)["revision"]
		self.assertRaises(frappe.PermissionError, api.save_layout, self.page, rev, {key: {"roles": []}})
		frappe.set_user("Administrator")
		self.save({key: {"roles": [], "disabled": True}})
		package = api.export_dashboard(self.page)
		preview = api.preview_dashboard_import(self.page, json.dumps(package), replace=1)
		self.assertTrue(preview["ready"], preview)
		self.assertTrue(package["widgets"][key]["disabled"])
		self.assertNotIn("edit_layout", package["navigation"]["widgets"][key])
		package["navigation"]["widgets"][key]["edit_layout"] = True
		with self.assertRaises(frappe.ValidationError):
			api.preview_dashboard_import(self.page, json.dumps(package), replace=1)
		frappe.set_user(self.fixture.reader)
		check_hidden()
		frappe.set_user("Administrator")
		self.save({key: {"disabled": False}})
		frappe.set_user(self.fixture.other)
		self.assertIn(key, {w["id"] for w in api.get_dashboard(self.page)["widgets"]})

	def test_combined_filters_and_dependency_transfer(self):
		sources = [
			{"doctype": "Note", "filters": [["Note", "public", "=", 1]]},
			{"doctype": "ToDo", "filters": [["ToDo", "status", "=", "Open"]]},
		]
		self.save(
			{"user-list": {"kind": "assigned", "list_sources": sources, "roles": ["Desk User"], "limit": 2}}
		)
		copy = "List Copy " + uuid4().hex[:8]
		api.create_dashboard(copy, source=self.page, public=1)
		copied = next(w for w in api.get_dashboard(copy)["widgets"] if w["id"] == "user-list")
		self.assertEqual(copied["list_sources"], sources)
		preset = api.save_preset(self.page, "My lists", {"kind": "assigned", "list_sources": sources})
		self.assertEqual(api.preview_widget(self.page, {"preset": preset})["list_sources"], sources)
		file = api.export_dashboard(self.page)
		requirements = {(r["doctype"], r["name"]) for r in file["requirements"]}
		self.assertTrue({("DocType", "Note"), ("DocType", "ToDo"), ("Role", "Desk User")} <= requirements)
		self.assertEqual(file["widgets"]["user-list"]["list_sources"], sources)
		self.assertNotIn("data", file["widgets"]["user-list"])
		preview = api.preview_dashboard_import(self.page, json.dumps(file), replace=1)
		self.assertTrue(preview["ready"], preview)
		with self.assertRaises(frappe.PermissionError):
			self.save(
				{"user-list": {"list_sources": [{"doctype": "Note", "filters": [["bad-field", "=", 1]]}]}}
			)
