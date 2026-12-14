from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from dinext_common.portal import desk_search, native_search
from dinext_common.portal.language import SearchQuery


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
		config = frappe._dict(language="ru", sources=[frappe._dict(document_type="Note")])
		with (
			patch.object(frappe, "form_dict", {"cmd": desk_search.METHOD}),
			patch.object(frappe, "response", {}) as response,
			patch.object(desk_search.search_settings, "settings", return_value=config),
			patch.object(desk_search.search, "can_search", return_value=True),
			patch.object(desk_search.search, "search", return_value=[hit("Document", "revision")]),
			patch.object(native_search, "matches", return_value=[]),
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

	def test_standard_types_follow_current_global_settings_and_access(self):
		user = Mock()
		user.get_can_read.return_value = ["Task", "Note", "Address"]
		with (
			patch.object(frappe, "get_user", return_value=user),
			patch.object(native_search, "get_doctypes_for_global_search", return_value=["Note", "Item", "Task"]) as settings,
		):
			self.assertEqual(native_search.allowed_types(), ["Note", "Task"])
			self.assertEqual(native_search.allowed_types("Address"), [])
			self.assertEqual(native_search.allowed_types("Item"), [])
			settings.return_value = ["Task"]
			self.assertEqual(native_search.allowed_types(), ["Task"])
			user.get_can_read.return_value = []
			self.assertEqual(native_search.allowed_types("Task"), [])

	def test_dynamic_types_remain_ordinary_results_alongside_revisions(self):
		config = frappe._dict(language="ru", sources=[])
		ordinary = hit("Task", "T-1")
		ordinary["score"] = 40
		with (
			patch.object(frappe, "form_dict", {"cmd": desk_search.METHOD}),
			patch.object(frappe, "response", {}) as response,
			patch.object(desk_search.search_settings, "settings", return_value=config),
			patch.object(desk_search.search, "can_search", return_value=True),
			patch.object(desk_search.search, "search", return_value=[hit("Document", "revision")]),
			patch.object(native_search, "matches", return_value=[ordinary]) as lookup,
		):
			self.assertEqual([r.name for r in desk_search.search_global("договоров")], ["T-1"])
			self.assertEqual(response["dinext_search_links"][0].name, "revision")
			self.assertEqual(lookup.call_args.args[3], {("Document", "revision")})

	def test_ordinary_suggestions_follow_outer_filter_without_leaking_sidecar(self):
		config = frappe._dict(language="ru", sources=[])
		def outer(*args, **kwargs):
			rows = desk_search.search_global(*args, **kwargs)
			return [row for row in rows if row.name != "managed"]
		with (
			patch.object(frappe, "form_dict", {"cmd": "frappe.desk.search.awesomebar_search"}),
			patch.object(frappe, "response", {}) as response,
			patch.object(frappe, "override_whitelisted_method", return_value="site.outer"),
			patch.object(frappe, "get_attr", return_value=outer),
			patch.object(desk_search.search_settings, "settings", return_value=config),
			patch.object(desk_search.search, "can_search", return_value=True),
			patch.object(desk_search.search, "search", return_value=[hit("Document", "revision")]),
			patch.object(native_search, "matches", return_value=[hit("Document", "managed"), hit("Note", "N")]),
		):
			self.assertEqual({r.name for r in desk_search.suggestions("договоров")}, {"N", "revision"})
			self.assertNotIn("dinext_search_links", response)
			self.assertIsNone(desk_search._suggestion_links.get())

	def test_stale_index_does_not_match_unreadable_fields_or_unindexed_title(self):
		doc = Mock(doctype="Note", docstatus=0, meta=Mock())
		doc.meta.get_global_search_fields.return_value = [
			frappe._dict(fieldname="secret", fieldtype="Data"),
			frappe._dict(fieldname="safe", fieldtype="Data"),
			frappe._dict(fieldname="passcode", fieldtype="Password"),
		]
		doc.meta.get_title_field.return_value = "title"
		doc.meta.has_field.return_value = False
		doc.meta.get_table_fields.return_value = []
		values = dict(title="Протокол договора", secret="договор", passcode="договор", safe="соглашение")
		doc.get.side_effect = values.get
		doc.apply_fieldlevel_read_permissions.side_effect = lambda: values.pop("secret", None)
		doc.has_permission.return_value = True
		with patch.object(frappe, "get_doc", return_value=doc):
			self.assertIsNone(native_search._project("Note", "N", [SearchQuery("договорами")], None))
			doc.apply_fieldlevel_read_permissions.assert_called_once()
			doc.has_permission.return_value = False
			self.assertIsNone(native_search._project("Note", "N", [SearchQuery("соглашениями")], None))

	def test_matches_searchable_child_rows_but_not_removed_rows(self):
		child = Mock(docstatus=0)
		child.parent = "N"
		child.meta.get_global_search_fields.return_value = [frappe._dict(fieldname="value", fieldtype="Data")]
		child.get.return_value = "протокол"
		parent = Mock()
		parent.name = "N"
		parent.meta.get_global_search_fields.return_value = []
		parent.meta.get_table_fields.return_value = [frappe._dict(fieldname="items")]
		parent.get.return_value = [child]
		self.assertEqual(list(native_search._visible_text(parent)), ["протокол"])
		child.docstatus = 2
		self.assertEqual(list(native_search._visible_text(parent)), [])
		parent.get.return_value = None
		self.assertEqual(list(native_search._visible_text(parent)), [])

	def test_next_batch_does_not_reorder_visible_results(self):
		data = [hit("Task", str(i)) for i in range(native_search.BATCH_SIZE + 1)]
		data[-1]["score"] = 40
		with patch.object(native_search, "matches", side_effect=lambda *args: data[:args[-1]]):
			first, _ = desk_search._russian_page([], "", {}, [], 0, native_search.BATCH_SIZE)
			more, _ = desk_search._russian_page([], "", {}, [], len(first), 10)
		self.assertEqual(len(first), native_search.BATCH_SIZE)
		self.assertEqual([r.name for r in more], [data[-1]["name"]])

	def test_variants_quoted_literals_identifiers_and_prefixes(self):
		self.assertIn("человек", native_search.inflections("людьми"))
		self.assertIn("договор", native_search.inflections("договорами"))
		self.assertEqual(native_search.russian_queries("project", "ru"), [])
		self.assertEqual(native_search.russian_queries("договора", "literal"), [])
		self.assertTrue(native_search._score(SearchQuery("договорными услугами"), "договорная услуга"))
		self.assertFalse(native_search._score(SearchQuery('"договор"'), "договорами"))
		self.assertFalse(native_search._score(SearchQuery("УК-14"), "УК-140"))
		self.assertTrue(native_search._score(SearchQuery("специа"), "специалист"))
