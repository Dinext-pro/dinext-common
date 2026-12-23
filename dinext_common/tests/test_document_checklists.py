from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.share import add_docshare
from frappe.tests.utils import FrappeTestCase

from dinext_common.checklists import api, schema
from dinext_common.tests import checklist_ui


class TestDocumentChecklists(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.fixture = checklist_ui.seed()
		cls.doctype = cls.fixture["doctype"]
		frappe.db.commit()
		cls.addClassCleanup(cls.remove_fixture)

	@classmethod
	def remove_fixture(cls):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		checklist_ui.cleanup(cls.doctype)
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("checklist_test")
		self.addCleanup(self.rollback)
		self.doc = frappe.get_doc(self.doctype, self.fixture["first"])

	def rollback(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="checklist_test")
		frappe.clear_document_cache(schema.SETTINGS, schema.SETTINGS)

	def detail(self, name=None):
		return api.detail(self.doctype, name or self.doc.name)

	def save(self, state=None, *, lists=None, items=None):
		state = state or self.detail()
		return api.save(self.doctype, self.doc.name, str(state["modified"]), {
			"lists": state["lists"] if lists is None else lists,
			"items": state["items"] if items is None else items,
		})

	def list_data(self, title, marks=()):
		key = uuid4().hex
		return {"checklist_key": key, "title": title}, [
			{"checklist_key": key, "subject": f"Item {index}", "completed": mark}
			for index, mark in enumerate(marks)
		]

	def add_list(self, marks=(0,), title="Release"):
		data, items = self.list_data(title, marks)
		return self.save(lists=[data], items=items)

	def test_custom_document_type_is_configurable_and_idempotent(self):
		settings = frappe.get_single(schema.SETTINGS)
		before = frappe.get_all("Custom Field", filters={"dt": self.doctype}, pluck="name")
		settings.save()
		self.assertEqual(set(before), set(frappe.get_all("Custom Field", filters={"dt": self.doctype}, pluck="name")))
		self.assertEqual(frappe.get_meta(self.doctype).get_field(schema.ITEMS).options, schema.ITEM_TYPE)
		order = [field.fieldname for field in frappe.get_meta(self.doctype).fields]
		self.assertGreater(order.index(schema.TAB), order.index("stage"))
		self.assertTrue(self.detail()["summary"]["can_add"])

	def test_first_install_enables_task_once(self):
		settings = frappe.get_single(schema.SETTINGS)
		settings.set("enabled_doctypes", [])
		with patch.object(schema.frappe, "get_single", return_value=settings), patch.object(settings, "save") as save:
			schema.install_defaults()
			schema.install_defaults()

		self.assertEqual([row.reference_doctype for row in settings.enabled_doctypes], ["Task"])
		save.assert_called_once_with(ignore_permissions=True)

	def test_first_install_defaults_preserve_a_configured_selection(self):
		settings = frappe.get_single(schema.SETTINGS)
		settings.set("enabled_doctypes", [])
		settings.append("enabled_doctypes", {"reference_doctype": self.doctype})
		with patch.object(schema.frappe, "get_single", return_value=settings), patch.object(settings, "save") as save:
			schema.install_defaults()

		self.assertEqual([row.reference_doctype for row in settings.enabled_doctypes], [self.doctype])
		save.assert_not_called()

	def test_migrate_restores_layout_and_keeps_existing_lists_on_a_disabled_host(self):
		self.add_list(marks=(1, 0))
		settings = frappe.get_single(schema.SETTINGS)
		settings.set("enabled_doctypes", [row for row in settings.enabled_doctypes if row.reference_doctype != self.doctype])
		settings.save()
		tab = frappe.db.get_value("Custom Field", {"dt": self.doctype, "fieldname": schema.TAB}, "name")
		frappe.db.set_value("Custom Field", tab, "insert_after", None)
		make_property_setter(
			self.doctype, None, "field_order",
			frappe.as_json(["details_tab", schema.TAB, "subject", "workflow_tab", "reference_user", "stage"]),
			"Data", for_doctype=True, validate_fields_for_doctype=False,
		)
		business = [
			field.fieldname for field in frappe.get_meta(self.doctype, cached=False).fields
			if field.fieldname not in schema.FIELD_NAMES
		]
		saved = self.detail()
		history = api.history(self.doctype, self.doc.name)
		for _iteration in range(2):
			schema.after_migrate()
			fields = [field.fieldname for field in frappe.get_meta(self.doctype).fields]
			self.assertEqual(fields, [*business, *schema.FIELD_NAMES])
			self.assertEqual(frappe.db.get_value("Custom Field", tab, "insert_after"), business[-1])
			self.assertEqual(self.detail(), saved)
			self.assertEqual(api.history(self.doctype, self.doc.name), history)
			self.assertNotIn(self.doctype, schema.enabled_types())

	def test_configure_finishes_a_partial_checklist_layout(self):
		frappe.db.delete("Custom Field", {"dt": self.doctype, "fieldname": schema.EDITOR})
		frappe.clear_cache(doctype=self.doctype)
		settings = frappe.get_single(schema.SETTINGS)
		# Recreating an HTML control needs no column or implicit DDL commit.
		with patch.object(frappe.db, "updatedb"):
			schema.configure(settings)

		fields = [field.fieldname for field in frappe.get_meta(self.doctype).fields]
		self.assertEqual(fields[-len(schema.FIELD_NAMES):], list(schema.FIELD_NAMES))

	def test_checklist_only_save_preserves_a_missing_parent_link(self):
		missing_user = f"{uuid4().hex}@example.invalid"
		frappe.db.set_value(self.doctype, self.doc.name, "reference_user", missing_user)
		with self.assertRaises(frappe.LinkValidationError):
			self.doc.reload().save()
		frappe.clear_messages()

		saved = self.add_list(marks=(1, 0))

		self.assertEqual(saved["summary"]["status"], "In Progress")
		self.assertEqual(frappe.db.get_value(self.doctype, self.doc.name, "reference_user"), missing_user)
		events = api.history(self.doctype, self.doc.name)["events"]
		self.assertEqual(len(events), 1)
		self.assertEqual(events[0]["actor"], "Administrator")
		with self.assertRaises(frappe.LinkValidationError):
			self.doc.reload().save()
		frappe.clear_messages()

	def test_checklist_only_save_rejects_invalid_item_links(self):
		missing_user = f"{uuid4().hex}@example.invalid"
		frappe.db.set_value(self.doctype, self.doc.name, "reference_user", missing_user)
		state = self.detail()
		checklist, items = self.list_data("Release", (1,))
		items[0]["subject"] = f"{uuid4().hex}@example.invalid"
		# Exercise a configured Link in a real item row without altering the shared table schema.
		subject = frappe.get_meta(schema.ITEM_TYPE).get_field("subject")
		with patch.object(subject, "fieldtype", "Link"), patch.object(subject, "options", "User"):
			with self.assertRaises(frappe.LinkValidationError) as error:
				self.save(state, lists=[checklist], items=items)
		self.assertIn(items[0]["subject"], str(error.exception))
		self.assertNotIn(missing_user, str(error.exception))
		frappe.clear_messages()
		self.assertEqual(self.detail(), state)
		self.assertFalse(api.history(self.doctype, self.doc.name)["events"])

	def test_incompatible_types_are_rejected(self):
		settings = frappe.get_single(schema.SETTINGS)
		for doctype in (schema.SETTINGS, schema.LIST_TYPE, "DocType"):
			with self.subTest(doctype=doctype):
				settings.append("enabled_doctypes", {"reference_doctype": doctype})
				with self.assertRaises(frappe.ValidationError):
					settings.save()
				settings.enabled_doctypes.pop()

	def test_disabling_allows_finishing_but_blocks_new_lists(self):
		saved = self.add_list()
		settings = frappe.get_single(schema.SETTINGS)
		settings.set("enabled_doctypes", [row for row in settings.enabled_doctypes if row.reference_doctype != self.doctype])
		settings.save()
		self.assertFalse(self.detail()["summary"]["can_add"])
		saved["items"][0]["completed"] = 1
		self.assertEqual(self.save(saved)["summary"]["status"], "Completed")
		new = self.list_data("Additional list")[0]
		with self.assertRaises(frappe.PermissionError):
			self.save(lists=[*saved["lists"], new])
		settings.append("enabled_doctypes", {"reference_doctype": self.doctype})
		settings.save()
		self.assertTrue(self.detail()["summary"]["can_add"])
		self.assertEqual(len(self.detail()["lists"]), 1)

	def test_lists_are_independent_and_progress_is_weighted(self):
		first, items_a = self.list_data("First", (1, 0))
		second, items_b = self.list_data("Second", (1, 1, 1, 1, 0, 0, 0, 0))
		saved = self.save(lists=[first, second], items=items_a + items_b)
		self.assertEqual([row["done"] for row in saved["lists"]], [1, 4])
		self.assertEqual((saved["summary"]["done"], saved["summary"]["total"]), (5, 10))
		self.assertEqual(self.detail(self.fixture["second"])["lists"], [])

	def test_empty_and_nonempty_statuses(self):
		empty, _ = self.list_data("Empty")
		saved = self.save(lists=[empty], items=[])
		self.assertEqual(saved["summary"]["status"], "Not Started")
		self.assertEqual(saved["summary"]["total"], 0)
		second, rows = self.list_data("QA", (1,))
		saved = self.save(saved, lists=[empty, second], items=rows)
		self.assertEqual(saved["summary"]["status"], "Completed")
		saved["items"][0]["completed"] = 0
		self.assertEqual(self.save(saved)["summary"]["status"], "Not Started")

	def test_duplicate_and_blank_titles(self):
		for title in ("", "  ", "RELEASE", "a" * 141):
			with self.subTest(title=title):
				first, _ = self.list_data("Release")
				second, _ = self.list_data(title)
				with self.assertRaises(frappe.ValidationError):
					self.save(lists=[first, second], items=[])

	def test_rename_and_reorder_keep_the_original_item_relationships(self):
		first, a = self.list_data("First", (1,))
		second, b = self.list_data("Second", (0,))
		data = self.save(lists=[first, second], items=a + b)
		data["lists"][0]["title"] = "First renamed"
		data["lists"].reverse()
		saved = self.save(data)
		self.assertEqual([row["title"] for row in saved["lists"]], ["Second", "First renamed"])
		self.assertEqual(saved["items"][0]["checklist_key"], first["checklist_key"])

	def test_template_repeat_and_copy_are_independent(self):
		template_name = self.fixture["template"]
		prepared = api.prepare_list(self.doctype, self.doc.name, "Release", template_name)
		first = self.save(lists=[prepared["list"]], items=prepared["items"])
		prepared = api.prepare_list(self.doctype, self.doc.name, "Release", template_name)
		self.assertEqual(prepared["list"]["title"], "Release (2)")
		self.save(lists=[*first["lists"], prepared["list"]], items=[*first["items"], *prepared["items"]])
		template = frappe.get_doc(schema.TEMPLATE, template_name)
		template.items[0].subject = "Changed template"
		template.save()
		self.assertEqual(self.detail()["items"][0]["subject"], "Collect files")

	def test_global_and_inactive_template_visibility(self):
		global_template = frappe.get_doc({
			"doctype": schema.TEMPLATE, "template_name": "Global " + uuid4().hex,
		}).insert()
		self.assertIn(global_template.name, api.templates(self.doctype, self.doc.name))
		global_template.enabled = 0
		global_template.save()
		self.assertNotIn(global_template.name, api.templates(self.doctype, self.doc.name))
		with self.assertRaises(frappe.ValidationError):
			api.prepare_list(self.doctype, self.doc.name, "Inactive", global_template.name)

	def test_history_uses_server_author_and_time_and_survives_removal(self):
		saved = self.add_list((0,))
		row = saved["items"][0]
		row.update(completed=1, completed_by="spoofed", completed_at="1999-01-01")
		saved = self.save(saved)
		self.assertEqual(saved["items"][0]["completed_by"], "Administrator")
		self.assertNotEqual(str(saved["items"][0]["completed_at"]), "1999-01-01")
		saved["items"][0]["completed"] = 0
		saved = self.save(saved)
		self.assertIsNone(saved["items"][0]["completed_at"])
		self.save(saved)
		self.save(lists=[], items=[])
		events = api.history(self.doctype, self.doc.name)["events"]
		self.assertEqual([event.completed for event in events], [0, 1])
		self.assertTrue(all(event.actor == "Administrator" for event in events))
		self.assertEqual(self.detail()["summary"]["count"], 0)

	def test_history_is_immutable_even_to_admin(self):
		self.add_list((1,))
		event = frappe.get_doc(schema.EVENT, api.history(self.doctype, self.doc.name)["events"][0].name)
		event.actor = "spoofed"
		with self.assertRaises(frappe.PermissionError):
			event.save()

	def test_copy_has_no_checklist_or_history(self):
		self.add_list((1,))
		doc = frappe.get_doc(self.doctype, self.doc.name)
		copy = frappe.copy_doc(doc)
		copy.insert()
		self.assertEqual(self.detail(copy.name)["lists"], [])
		self.assertEqual(api.history(self.doctype, copy.name)["events"], [])

	def test_foreign_item_name_and_stale_saves_are_rejected(self):
		earlier = self.detail()
		saved = self.add_list()
		with self.assertRaises(frappe.TimestampMismatchError):
			self.save(earlier)
		saved["items"][0]["name"] = "Unknown checklist item"
		with self.assertRaises(frappe.ValidationError):
			self.save(saved)
		self.assertEqual(self.detail()["summary"]["done"], 0)

	def test_cancelled_document_is_read_only_and_submitted_can_be_updated(self):
		self.add_list()
		self.doc.reload().submit()
		saved = self.detail()
		self.assertTrue(saved["summary"]["can_edit"])
		saved["items"][0]["completed"] = 1
		self.assertEqual(self.save(saved)["summary"]["done"], 1)
		self.doc.reload().cancel()
		cancelled = self.detail()
		self.assertFalse(cancelled["summary"]["can_edit"])
		with self.assertRaises(frappe.PermissionError):
			self.save(cancelled, lists=[], items=[])

	def test_batch_summary_omits_unreadable_documents(self):
		self.add_list((1,))
		batch = api.board_summaries(self.doctype, [self.doc.name, self.fixture["second"]])
		self.assertEqual(batch[self.doc.name]["done"], 1)
		self.assertTrue(batch[self.fixture["second"]]["can_add"])
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			api.detail(self.doctype, self.doc.name)

	def test_shared_reader_can_open_checklists_without_permission_dialogs(self):
		self.add_list((1,))
		reader = frappe.get_doc({
			"doctype": "User", "email": f"checklist-reader-{uuid4().hex}@example.test",
			"first_name": "Checklist QA Reader", "send_welcome_email": 0, "roles": [{"role": "Blogger"}],
		}).insert().name
		add_docshare(self.doctype, self.doc.name, user=reader, read=1, notify=0)
		frappe.set_user(reader)
		messages = list(frappe.message_log)
		batch = api.board_summaries(self.doctype, [self.doc.name, self.fixture["second"]])
		self.assertEqual(set(batch), {self.doc.name})
		for summary in (batch[self.doc.name], self.detail()["summary"]):
			self.assertEqual(summary["done"], 1)
			self.assertFalse(summary["can_edit"])
			self.assertFalse(summary["can_add"])
		self.assertEqual(frappe.message_log, messages)

	def test_failed_parent_validation_does_not_create_history(self):
		self.add_list((0,))
		self.doc.reload()
		self.doc.get(schema.ITEMS)[0].completed = 1
		self.doc.subject = None
		with self.assertRaises(frappe.MandatoryError):
			self.doc.save()
		self.assertEqual(api.history(self.doctype, self.doc.name)["events"], [])
		self.assertEqual(self.detail()["summary"]["done"], 0)


	def test_reusing_a_removed_name_creates_a_new_history_group(self):
		initial = self.add_list((1,))
		self.save(lists=[], items=[])
		recreated = self.add_list((1,))
		self.assertNotEqual(initial["lists"][0]["checklist_key"], recreated["lists"][0]["checklist_key"])
		keys = {event.checklist_key for event in api.history(self.doctype, self.doc.name)["events"]}
		self.assertEqual(keys, {initial["lists"][0]["checklist_key"], recreated["lists"][0]["checklist_key"]})

	def test_rename_preserves_record_history(self):
		self.add_list((1,))
		new = self.doc.name + "-renamed"
		frappe.rename_doc(self.doctype, self.doc.name, new)
		self.assertTrue(self.detail(new)["has_history"])
		self.assertEqual(len(api.history(self.doctype, new)["events"]), 1)

	def test_adding_and_removing_an_unfinished_item_recalculates_progress(self):
		saved = self.add_list((1,))
		additional = {"checklist_key": saved["lists"][0]["checklist_key"], "subject": "New item", "completed": 0}
		saved = self.save(saved, items=[*saved["items"], additional])
		self.assertEqual(saved["summary"]["status"], "In Progress")
		saved = self.save(saved, items=saved["items"][:1])
		self.assertEqual(saved["summary"]["status"], "Completed")
		saved = self.save(saved, items=[])
		self.assertEqual(saved["summary"]["status"], "Not Started")
		self.assertEqual(saved["summary"]["total"], 0)

	def test_large_lists_keep_exact_totals(self):
		lists = []
		items = []
		for index in range(50):
			row, children = self.list_data(f"List {index}", (1,) * 9 + (0,))
			lists.append(row)
			items += children
		saved = self.save(lists=lists, items=items)
		self.assertEqual((saved["summary"]["count"], saved["summary"]["done"], saved["summary"]["total"]), (50, 450, 500))
		first = api.history(self.doctype, self.doc.name)
		second = api.history(self.doctype, self.doc.name, before=first["next"])
		self.assertEqual(len(first["events"]), 100)
		self.assertEqual(len(second["events"]), 100)
		self.assertTrue({row.name for row in first["events"]}.isdisjoint(row.name for row in second["events"]))


	def test_translations_include_checklist_metadata_and_status(self):
		previous = frappe.local.lang
		try:
			frappe.local.lang = "ru"
			self.assertEqual(frappe._("Checklists"), "Чек-листы")
			self.assertEqual(frappe._("Add Checklist"), "Добавить чек-лист")
			self.assertEqual(frappe._("Completed", context="Checklist"), "Выполнен")
		finally:
			frappe.local.lang = previous
