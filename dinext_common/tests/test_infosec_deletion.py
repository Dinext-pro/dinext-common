from __future__ import annotations

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase


class TestInformationSecurityDeletion(TestCase):
	def test_saved_document_projects_native_fields_without_hidden_values(self):
		from dinext_common.infosec.deletion import project_document

		fields = [
			frappe._dict(fieldname="project_name", fieldtype="Data"),
			frappe._dict(fieldname="status", fieldtype="Select"),
			frappe._dict(fieldname="api_token", fieldtype="Data"),
			frappe._dict(fieldname="api_key", fieldtype="Password"),
			frappe._dict(fieldname="private_reference", fieldtype="Link", permlevel=1),
			frappe._dict(fieldname="description", fieldtype="Text Editor"),
		]
		data = frappe._dict(
			name="PROJ-1",
			docstatus=0,
			project_name="Audit trial",
			status="Open",
			api_token="token-value",
			api_key="password-value",
			private_reference="hidden-id",
			description="free text containing an access token",
		)
		self.assertEqual(
			project_document(data, SimpleNamespace(fields=fields)),
			{"name": "PROJ-1", "docstatus": 0, "project_name": "Audit trial", "status": "Open"},
		)

	def test_projected_version_preserves_allowed_nested_child_changes_only(self):
		from dinext_common.infosec.deletion import project_version

		row_meta = SimpleNamespace(
			fields=[
				frappe._dict(fieldname="quantity", fieldtype="Float"),
				frappe._dict(fieldname="internal_key", fieldtype="Data"),
			]
		)
		meta = SimpleNamespace(
			fields=[
				frappe._dict(fieldname="status", fieldtype="Select"),
				frappe._dict(fieldname="lines", fieldtype="Table", options="Generic Line"),
				frappe._dict(fieldname="credential", fieldtype="Password"),
			]
		)
		data = {
			"changed": [["status", "Open", "Closed"], ["credential", "old-secret", "new-secret"]],
			"row_changed": [["lines", 0, "row-1", [["quantity", "1", "2"], ["internal_key", "a", "b"]]]],
			"removed": [["lines", {"name": "row-2", "quantity": 3, "internal_key": "secret"}]],
			"updater_reference": {"payload": "arbitrary content"},
		}
		self.assertEqual(
			project_version(data, meta, get_meta=lambda doctype: row_meta),
			{
				"changed": [["status", "Open", "Closed"]],
				"removed": [["lines", {"name": "row-2", "quantity": 3}]],
				"row_changed": [["lines", 0, "row-1", [["quantity", "1", "2"]]]],
			},
		)

	def test_deletion_projects_distinct_version_identities_when_names_are_reused(self):
		from dinext_common.infosec import deletion

		class Meta(SimpleNamespace):
			name = "Project"

		class Project(frappe._dict):
			meta = Meta(fields=[])

		project = Project(doctype="Project", name="AUDIT-REUSE", creation="2026-12-02 01:00:00")
		calls = []

		def versions(table, filters, fields, **kwargs):
			calls.append((table, filters, kwargs["for_update"]))
			return [
				frappe._dict(
					name="version-current", owner="Administrator", creation=project.creation, data="!"
				)
			]

		with patch.object(frappe, "db", SimpleNamespace(get_values=versions)):
			self.assertEqual(
				deletion._versions(project),
				[
					{
						"name": "version-current",
						"owner": "Administrator",
						"creation": project.creation,
						"changes": {},
					}
				],
			)
		self.assertEqual(
			calls,
			[
				(
					"Version",
					{
						"ref_doctype": "Project",
						"docname": "AUDIT-REUSE",
						"creation": (">=", project.creation),
					},
					True,
				)
			],
		)

	def test_advisory_lock_survives_commit_and_excludes_another_database_connection(self):
		if not getattr(frappe.local, "db", None):
			self.skipTest("Frappe site connection is required")
		from dinext_common.infosec import deletion, journal

		user = f"audit-lock-test-{uuid4().hex}@example.invalid"
		with journal.independent_transaction():
			self.assertTrue(deletion._account_lock(user, acquire=True))
			frappe.db.commit()
			with journal.independent_transaction():
				self.assertFalse(deletion._account_lock(user, acquire=True))
			self.assertTrue(deletion._account_lock(user, acquire=False))
		with journal.independent_transaction():
			self.assertTrue(deletion._account_lock(user, acquire=True))
			self.assertTrue(deletion._account_lock(user, acquire=False))


class TestNativeAuditedDeletion(FrappeTestCase):
	def test_native_user_deletion_is_denied_while_a_session_is_active(self):
		from frappe.utils import add_days, now, now_datetime

		from dinext_common.infosec import deletion, journal, settings

		email = f"audit-session-fixture-{uuid4().hex}@example.invalid"
		user = frappe.get_doc({
			"doctype": "User", "email": email, "first_name": "Audit Session Fixture",
			"enabled": 1, "send_welcome_email": 0,
		}).insert(ignore_permissions=True)
		session = frappe.qb.DocType("Sessions")
		sid = uuid4().hex
		(
			frappe.qb.into(session)
			.columns(session.user, session.sid, session.status, session.lastupdate, session.sessiondata)
			.insert(user.name, sid, "Active", now_datetime(), "{}")
			.run()
		)
		session_rows = frappe.qb.from_(session).select(session.sid).where(session.sid == sid)
		with patch.object(settings, "is_enabled", return_value=True):
			with self.assertRaises(deletion.ActiveUserSessions):
				frappe.delete_doc("User", user.name, ignore_permissions=True)
			self.assertTrue(frappe.db.get_value("User", user.name, "enabled"))
			self.assertEqual(session_rows.run(pluck=True), [sid])
			frappe.qb.update(session).set(session.lastupdate, add_days(now_datetime(), -365)).where(
				session.sid == sid
			).run()
			frappe.cache.hset("session", sid, {"data": {"last_updated": now(), "session_expiry": "01:00:00"}})
			try:
				with self.assertRaises(deletion.ActiveUserSessions):
					frappe.delete_doc("User", user.name, ignore_permissions=True)
			finally:
				frappe.cache.hdel("session", sid)
			frappe.delete_doc("User", user.name, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("User", user.name))
		self.assertFalse(session_rows.run())
		entry = frappe.db.get_value(
			"Audit Event Intake", {"kind": "identity.user", "target_name": user.name, "outcome": "success"},
			"details",
		)
		self.assertEqual(frappe.parse_json(entry)["operation"], "delete")
		with journal.independent_transaction():
			denials = frappe.db.get_values(
				journal.INTAKE, {"kind": "identity.user", "target_name": user.name, "outcome": "denied"},
				["name", "details"], as_dict=True,
			)
			self.assertEqual(len(denials), 2)
			for denial in denials:
				self.assertEqual(frappe.parse_json(denial.details)["mechanism"], "active_sessions")
				frappe.db.delete(journal.INTAKE, {"name": denial.name})

	def test_native_delete_preserves_versions_and_commits_the_snapshot_in_the_same_transaction(self):
		from dinext_common.infosec import deletion, settings

		note = frappe.get_doc({
			"doctype": "Note",
			"title": "Audit lifecycle fixture " + uuid4().hex,
			"content": "Synthetic text",
		}).insert(ignore_permissions=True)
		frappe.get_doc({
			"doctype": "Version", "ref_doctype": "Note", "docname": note.name,
			"data": frappe.as_json({"changed": [["title", "Previous title", note.title], ["public", 0, 1]]}),
		}).insert(ignore_permissions=True)
		with (
			patch.object(settings, "is_enabled", return_value=True),
			patch.object(settings, "archives", side_effect=lambda doctype: doctype == "Note"),
		):
			frappe.delete_doc("Note", note.name, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("Note", note.name))
		snapshot_id = frappe.db.get_value(deletion.SNAPSHOT, {"target_type": "Note", "target_name": note.name})
		self.assertTrue(snapshot_id)
		result = deletion.get_snapshot(snapshot_id)
		self.assertEqual(result["snapshot"]["title"], note.title)
		self.assertEqual(result["versions"][0]["changes"]["changed"], [["title", "Previous title", note.title]])
		entry = frappe.db.get_value(
			"Audit Event Intake", {"kind": "object.delete", "target_type": "Note", "target_name": note.name},
			["outcome", "details"], as_dict=True,
		)
		self.assertEqual(entry.outcome, "success")
		self.assertEqual(frappe.parse_json(entry.details)["snapshot_id"], snapshot_id)

	def test_journal_links_follow_the_observed_document_instance_and_snapshot_permissions(self):
		from dinext_common.infosec import deletion, settings, workspace

		title = "Audit name reuse " + uuid4().hex
		note = frappe.get_doc({"doctype": "Note", "title": title}).insert(ignore_permissions=True)
		read = {
			"kind": "object.access", "outcome": "success", "source": "desk",
			"target_type": note.doctype, "target_name": note.name,
			"details": {"operation": "read", "document_created_at": str(note.creation)},
		}
		self.assertIn("target_route", workspace._journal_row(read, False))
		legacy = {**read, "details": {"operation": "read"}}
		self.assertNotIn("target_route", workspace._journal_row(legacy, False))

		with (
			patch.object(settings, "is_enabled", return_value=True),
			patch.object(settings, "archives", return_value=True),
		):
			frappe.delete_doc(note.doctype, note.name, ignore_permissions=True)
		snapshot_id = frappe.db.get_value(deletion.SNAPSHOT, {"target_type": note.doctype, "target_name": note.name})
		replacement = frappe.get_doc({"doctype": note.doctype, "title": title}).insert(
			ignore_permissions=True, set_name=note.name,
		)
		self.assertEqual(replacement.name, note.name)
		self.assertNotEqual(replacement.creation, note.creation)
		self.assertNotIn("target_route", workspace._journal_row(read, False))

		deleted = {**read, "kind": "object.delete", "details": {"operation": "delete", "snapshot_id": snapshot_id}}
		self.assertNotIn("target_route", workspace._journal_row(deleted, True))
		self.assertEqual(workspace._journal_row(deleted, True)["snapshot_id"], snapshot_id)
		self.assertNotIn("snapshot_id", workspace._journal_row(deleted, False))
		frappe.db.delete(deletion.SNAPSHOT, {"name": snapshot_id})
		self.assertNotIn("snapshot_id", workspace._journal_row(deleted, True))
