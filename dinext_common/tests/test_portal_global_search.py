from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from dinext_common.portal import desk_search


def hit(doctype, name):
	return {
		"doctype": doctype, "name": name, "title": "Соловьева", "score": 20,
		"summary": "Договор", "route": "/app/note/" + name,
	}


class TestDeskGlobalSearch(TestCase):
	def setUp(self):
		if not hasattr(frappe.local, "flags"):
			frappe.local.flags = frappe._dict(in_test=True)
			self.addCleanup(delattr, frappe.local, "flags")

	def test_removed_report_does_not_resurface_from_frequent_links(self):
		links = [{"route": "query-report/Portal Search"}, {"route": "query-report/General Ledger"}]
		boot = frappe._dict(frequently_visited_links=links)
		with (
			patch.object(desk_search.search_settings, "settings", return_value=None),
			patch.object(frappe, "db", Mock()) as db,
		):
			db.exists.return_value = None
			desk_search.add_to_boot(boot)
			self.assertEqual(boot.frequently_visited_links, links[1:])
			self.assertEqual(len(links), 2)
			boot.frequently_visited_links = links
			db.exists.return_value = "Portal Search"
			desk_search.add_to_boot(boot)
			self.assertEqual(boot.frequently_visited_links, links)

	def test_fresh_projection_replaces_raw_fields_and_unpublished_records(self):
		native = [
			{"doctype": "Note", "name": "a", "content": "private field"},
			{"doctype": "Note", "name": "b", "content": "unpublished"},
			{"doctype": "Task", "name": "t", "content": "visible"},
		]
		rows = desk_search._merge([hit("Note", "a")], native, {"Note"}, 0, 10)
		self.assertEqual([row["name"] for row in rows], ["a", "t"])
		self.assertNotIn("private", str(rows))
		self.assertEqual(rows[1], native[2])

	def test_page_counts_only_distinct_authorized_results(self):
		matches = [hit("Note", name) for name in ("a", "a", "b", "c")]
		rows = desk_search._merge(matches, [], {"Note"}, 1, 1)
		self.assertEqual([row.name for row in rows], ["b"])

	def test_provider_uses_same_response_separately_from_raw_documents(self):
		config = frappe._dict(sources=[frappe._dict(document_type="Note")])
		with (
			patch.object(frappe, "form_dict", {"cmd": desk_search.METHOD}),
			patch.object(frappe, "response", {}) as response,
			patch.object(desk_search.search_settings, "settings", return_value=config),
			patch.object(desk_search.search, "can_search", return_value=True),
			patch.object(desk_search.search, "search", return_value=[hit("Document", "revision")]),
			patch.object(desk_search.global_search, "search", return_value=[]),
		):
			self.assertEqual(desk_search.search_global("договоров"), [])
			self.assertEqual(response["dinext_search_links"][0].name, "revision")

	def test_disabled_site_preserves_global_search(self):
		with (
			patch.object(frappe, "form_dict", {"cmd": desk_search.METHOD}),
			patch.object(desk_search.search_settings, "settings", return_value=None),
			patch.object(desk_search.global_search, "search", return_value=["unchanged"]) as native,
		):
			self.assertEqual(desk_search.search_global("project", 10, 5, "Task"), ["unchanged"])
			native.assert_called_once_with("project", start=10, limit=5, doctype="Task")

	def test_direct_rpc_cannot_bypass_the_outer_document_filter(self):
		with patch.object(frappe, "form_dict", {"cmd": "dinext_common.portal.desk_search.search_global"}):
			with self.assertRaises(frappe.PermissionError):
				desk_search.search_global("договор")
