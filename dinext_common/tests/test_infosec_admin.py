from __future__ import annotations

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import frappe


class TestInformationSecurityAdministration(TestCase):
	def test_account_change_projects_allowed_values_and_classifies_disable(self):
		from dinext_common.infosec.admin_events import account_change

		before = frappe._dict(enabled=1, first_name="Alex", api_key="old-key", new_password="old-password")
		after = frappe._dict(enabled=0, first_name="Sam", api_key="new-key", new_password="new-password")
		self.assertEqual(
			account_change(before, after),
			(
				"block",
				[
					{"field": "enabled", "before": 1, "after": 0},
					{"field": "first_name", "before": "Alex", "after": "Sam"},
				],
			),
		)

	def test_role_deltas_ignore_child_row_order_and_identify_real_changes(self):
		from dinext_common.infosec.admin_events import role_membership_changes

		before = frappe._dict(roles=[frappe._dict(role="Viewer"), frappe._dict(role="Publisher")])
		reordered = frappe._dict(roles=list(reversed(before.roles)))
		after = frappe._dict(roles=[frappe._dict(role="Publisher"), frappe._dict(role="Author")])
		self.assertEqual(role_membership_changes(before, reordered), [])
		self.assertEqual(
			role_membership_changes(before, after),
			[{"field": "roles", "before": ["Publisher", "Viewer"], "after": ["Author", "Publisher"]}],
		)

	def test_permission_deltas_find_secondary_rules_changed_by_native_manager(self):
		from dinext_common.infosec.admin_events import permission_rule_changes

		before = [
			frappe._dict(role="Publisher", permlevel=0, if_owner=0, read=1, report=1),
			frappe._dict(role="Viewer", permlevel=0, if_owner=0, read=1),
		]
		after = [
			frappe._dict(role="Publisher", permlevel=0, if_owner=1, read=1, report=0),
			frappe._dict(role="Viewer", permlevel=0, if_owner=0, read=1),
		]
		self.assertEqual(
			[(identity, operation) for identity, operation, _ in permission_rule_changes(before, after)],
			[(("Publisher", 0, 0), "remove"), (("Publisher", 0, 1), "add")],
		)
		modified = [frappe._dict(role="Viewer", permlevel=0, if_owner=0, read=1, report=1)]
		self.assertEqual(
			list(permission_rule_changes(before[1:], modified)),
			[(("Viewer", 0, 0), "update", [{"field": "report", "before": 0, "after": 1}])],
		)

	def test_password_audit_records_proven_account_and_safe_mechanism_before_revocation(self):
		from frappe import sessions

		from dinext_common.infosec import admin_events, recorder, settings

		sequence = []
		secret = "test-password-do-not-audit"

		def native(user, password, doctype, fieldname, logout_all_sessions):
			self.assertEqual(
				(user, password, doctype, fieldname), ("user@example.invalid", secret, "User", "password")
			)
			self.assertFalse(logout_all_sessions)
			sequence.append("password")

		def record(event):
			self.assertEqual(event.kind, "identity.password")
			self.assertEqual(event.actor, "user@example.invalid")
			self.assertEqual(event.details, {"operation": "change", "mechanism": "reset_link"})
			self.assertNotIn(secret, str(event.envelope()))
			sequence.append("audit")

		def clear(*, user, keep_current, force):
			self.assertEqual(user, "user@example.invalid")
			self.assertTrue(keep_current and force and admin_events.forced_logout_in_progress())
			sequence.append("revoke")

		with (
			patch.object(settings, "is_enabled", return_value=True),
			patch.object(settings, "current_user", return_value="Guest"),
			patch.object(recorder, "record_change", side_effect=record),
			patch.object(sessions, "clear_sessions", side_effect=clear),
			admin_events._using_context("password_method", "reset_link"),
		):
			admin_events._native_password_writer(native)(
				"user@example.invalid", secret, logout_all_sessions=True
			)
		self.assertEqual(sequence, ["password", "audit", "revoke"])

	def test_session_refresh_evicts_native_cache_recreated_for_a_revoked_session(self):
		from dinext_common.infosec import admin_events, settings

		session = frappe._dict(user="user@example.invalid", sid="revoked-sid")
		evicted = []
		with (
			patch.object(settings, "is_enabled", return_value=True),
			patch.object(admin_events, "_session_metadata", return_value=None),
			patch.object(admin_events, "_evict_session", side_effect=evicted.append),
		):
			self.assertTrue(admin_events._native_session_refresh(lambda session, force: True)(session))
		self.assertEqual(evicted, ["revoked-sid"])

	def test_role_permission_manager_denial_is_observed_without_loading_target_rules(self):
		from dinext_common.infosec import admin_events, recorder, settings

		events = []
		with (
			patch.object(settings, "is_enabled", return_value=True),
			patch.object(settings, "current_user", return_value="visitor@example.invalid"),
			patch.object(frappe, "only_for", side_effect=frappe.PermissionError),
			patch.object(
				frappe.local, "information_security_administration_observed", None,
				create=not hasattr(frappe.local, "information_security_administration_observed"),
			),
			patch.object(recorder, "record_observation", side_effect=events.append),
			patch.object(
				admin_events,
				"_get_permission_rules",
				side_effect=AssertionError("Permission lookup before authorization"),
			),
			self.assertRaises(frappe.PermissionError),
		):
			admin_events._manage_permissions(lambda *args: None, "Project", "reset")
		self.assertEqual(
			[(event.kind, event.outcome, event.target_name, event.actor) for event in events],
			[("identity.permissions", "denied", "Project", "visitor@example.invalid")],
		)

	def test_role_permission_reset_records_removal_even_if_effective_values_match(self):
		from dinext_common.infosec import admin_events, recorder, settings

		rule = frappe._dict(role="Viewer", permlevel=0, if_owner=0, read=1)
		events = []
		with (
			patch.object(settings, "is_enabled", return_value=True),
			patch.object(settings, "current_user", return_value="administrator@example.invalid"),
			patch.object(frappe, "only_for"),
			patch.object(frappe, "db", SimpleNamespace(get_value=lambda *args, **kwargs: "Project")),
			patch.object(
				admin_events, "_get_permission_rules", side_effect=[([rule], True), ([rule], False)]
			),
			patch.object(recorder, "record_change", side_effect=events.append),
		):
			admin_events._manage_permissions(lambda *args: None, "Project", "reset")
		self.assertEqual(
			[(event.kind, event.details) for event in events],
			[
				(
					"identity.permissions",
					{"operation": "reset", "mechanism": "permission_manager"},
				)
			],
		)

	def test_account_deletion_records_original_values_and_keeps_guard_until_commit(self):
		from frappe.core.doctype.user.user import User
		from frappe.utils import CallbackManager

		from dinext_common.infosec import admin_events, deletion, recorder, settings

		account = admin_events.AuditUser.__new__(admin_events.AuditUser)
		account.__dict__.update(
			doctype="User",
			name="removed@example.invalid",
			enabled=1,
			first_name="Before",
			flags=frappe._dict(),
			roles=[frappe._dict(role="Viewer")],
		)
		steps = []

		def native_on_trash(doc):
			self.assertTrue(admin_events.forced_logout_in_progress())
			doc.enabled = 0
			steps.append("native cleanup")

		def account_lock(user, *, acquire):
			self.assertEqual(user, account.name)
			steps.append("guard acquired" if acquire else "guard released")
			return True

		def record(event):
			self.assertEqual(event.actor, "administrator@example.invalid")
			if event.kind == "identity.user":
				self.assertEqual(
					event.details["changes"][0], {"field": "enabled", "before": 1, "after": None}
				)
			steps.append(event.kind)

		db = SimpleNamespace(after_commit=CallbackManager(), after_rollback=CallbackManager())
		with (
			patch.object(frappe, "db", db),
			patch.object(settings, "is_enabled", return_value=True),
			patch.object(settings, "current_user", return_value="administrator@example.invalid"),
			patch.object(admin_events, "_user_permission_rows", return_value={}),
			patch.object(admin_events, "install_native_adapters"),
			patch.object(
				admin_events, "_all_user_sessions", side_effect=lambda *args: steps.append("revoke sessions")
			),
			patch.object(deletion, "_account_lock", side_effect=account_lock),
			patch.object(deletion, "_has_active_session", return_value=False),
			patch.object(recorder, "record_change", side_effect=record),
			patch.object(User, "on_trash", native_on_trash),
		):
			account.on_trash()
			self.assertEqual(steps, ["guard acquired", "revoke sessions", "native cleanup"])
			account.after_delete()
			self.assertEqual(steps[-2:], ["identity.user", "identity.permissions"])
			db.after_commit.run()
		self.assertEqual(steps[-1], "guard released")
