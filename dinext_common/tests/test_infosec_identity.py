from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

import frappe
from frappe.tests.utils import FrappeTestCase


class TestAuditEntityContext(TestCase):
	def test_maintenance_actor_label_is_not_rebound_to_a_current_account(self):
		from dinext_common.infosec.identity import event_context

		context = event_context(
			"journal.rotation", "success", actor="former-originator@example.invalid",
			target_type=None, target_name=None, source="maintenance",
		)
		self.assertEqual(context, {"subject_type": "system"})


class TestAuditEntityIdentity(FrappeTestCase):
	def new_note(self, name=None):
		return frappe.get_doc(
			{"doctype": "Note", "title": name or f"AUDIT-IDENTITY-{uuid4().hex}", "content": "Synthetic"}
		).insert(set_name=name)

	def context(self, doc, outcome="success", **kwargs):
		from dinext_common.infosec.identity import event_context

		kwargs.setdefault("target_creation", doc.creation)
		return event_context(
			"object.access", outcome, actor="Administrator", target_type=doc.doctype,
			target_name=doc.name, source="desk", target_kind="document", **kwargs,
		)

	def test_native_rename_keeps_identity_and_recreating_origin_gets_a_new_one(self):
		doc = self.new_note()
		original = self.context(doc)["target_id"]
		self.assertEqual(str(UUID(original)), original)

		new_name = f"{doc.name}-renamed"
		frappe.rename_doc("Note", doc.name, new_name, force=True, show_alert=False, rebuild_search=False)
		self.assertEqual(self.context(frappe.get_doc("Note", new_name))["target_id"], original)
		self.assertNotEqual(self.context(self.new_note(doc.name))["target_id"], original)

	def test_native_merge_keeps_destination_identity(self):
		source, destination = self.new_note(), self.new_note()
		source_id = self.context(source)["target_id"]
		destination_id = self.context(destination)["target_id"]
		frappe.rename_doc(
			"Note", source.name, destination.name, force=True, merge=True, show_alert=False, rebuild_search=False,
		)
		self.assertEqual(self.context(destination)["target_id"], destination_id)
		self.assertNotIn("target_id", self.context(source))
		self.assertNotEqual(self.context(self.new_note(source.name))["target_id"], source_id)

	def test_rollback_restores_original_mapping(self):
		doc = self.new_note()
		original = self.context(doc)["target_id"]
		new_name = f"{doc.name}-renamed"
		frappe.db.savepoint("before_audit_identity_rename")
		frappe.rename_doc("Note", doc.name, new_name, force=True, show_alert=False, rebuild_search=False)
		frappe.db.rollback(save_point="before_audit_identity_rename")
		self.assertEqual(self.context(doc)["target_id"], original)

	def test_native_delete_retires_identity_even_when_creation_is_reused(self):
		doc = self.new_note()
		original = self.context(doc)["target_id"]
		frappe.delete_doc("Note", doc.name, force=True)
		self.assertNotIn("target_id", self.context(doc))

		recreated = self.new_note(doc.name)
		frappe.db.set_value("Note", recreated.name, "creation", doc.creation, update_modified=False)
		recreated.reload()
		self.assertNotEqual(self.context(recreated)["target_id"], original)

	def test_denied_or_mismatched_target_has_no_id(self):
		doc = self.new_note()
		self.assertNotIn("target_id", self.context(doc, "denied"))
		self.assertNotIn("target_id", self.context(doc, target_creation="2000-01-01 00:00:00"))

	def test_programmatic_creation_change_keeps_the_live_document_identity(self):
		doc = self.new_note()
		original = self.context(doc)["target_id"]
		old_creation = doc.creation
		frappe.db.set_value(doc.doctype, doc.name, "creation", "2000-01-01 00:00:00", update_modified=False)
		doc.reload()
		self.assertEqual(str(doc.creation), "2000-01-01 00:00:00")
		self.assertEqual(self.context(doc)["target_id"], original)
		self.assertNotIn("target_id", self.context(doc, target_creation=old_creation))

	def test_native_definition_reload_preserves_the_definition_and_document_identities(self):
		from frappe.core.doctype.doctype.doctype import DocType
		from frappe.modules.import_file import import_doc

		from dinext_common.infosec.identity import event_context

		note = self.new_note()
		document_id = self.context(note)["target_id"]

		def definition_id():
			context = event_context(
				"object.access", "success", actor="Administrator", target_type="Note", target_name="Note",
				source="desk", target_kind="doctype",
			)
			return context["target_id"]

		original_definition_id = definition_id()
		original = frappe.get_doc("DocType", "Note")
		incoming = original.as_dict()
		incoming.pop("creation")
		frappe.db.savepoint("before_identity_definition_reload")
		try:
			# Import the same metadata through Frappe and keep this test inside the savepoint.
			with patch.dict(frappe.local.flags, in_migrate=True), patch.object(DocType, "on_update", return_value=None):
				reloaded = import_doc(incoming)
			self.assertNotEqual(str(reloaded.creation), str(original.creation))
			self.assertEqual(definition_id(), original_definition_id)
			self.assertEqual(self.context(note)["target_id"], document_id)
		finally:
			frappe.db.rollback(save_point="before_identity_definition_reload")
			frappe.clear_cache(doctype="Note")
		self.assertEqual(definition_id(), original_definition_id)
		self.assertEqual(self.context(note)["target_id"], document_id)

	def test_other_target_does_not_resolve_even_an_identical_actor_name(self):
		from dinext_common.infosec.identity import event_context

		context = event_context(
			"object.access", "success", actor="Administrator", target_type="User", target_name="Administrator",
			source="desk", target_kind="other",
		)
		self.assertIn("subject_id", context)
		self.assertNotIn("target_id", context)

	def test_native_impersonation_distinguishes_subject_and_initiator(self):
		from dinext_common.infosec.identity import event_context

		user = frappe.get_doc({
			"doctype": "User", "email": f"audit-{uuid4().hex}@example.invalid",
			"first_name": "Synthetic audit user", "send_welcome_email": 0,
		}).insert()
		with patch.object(frappe.local, "session", frappe._dict(user=user.name, data={"impersonated_by": "Administrator"})):
			context = event_context(
				"object.access", "success", actor="Administrator", target_type=None,
				target_name=None, source="desk",
			)
		self.assertEqual(context["subject_type"], "user")
		self.assertEqual(context["subject_id"], context["effective_user_id"])
		self.assertNotEqual(context["subject_id"], context["initiator_id"])
