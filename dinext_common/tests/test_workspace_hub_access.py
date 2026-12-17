"""Integration tests for destination permissions and Hub projection."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.dinext_dashboard.api import get_dashboard
from dinext_common.dinext_dashboard.providers.access import HubAccess
from dinext_common.tests.workspace_hub_access_ui import revoke, seed


def _card_labels(payload):
	return {row["title"] for row in payload["widgets"] if row["kind"] == "navigation"}


def _history(payload):
	return {row["kind"]: row["data"]["items"] for row in payload["widgets"] if row["kind"] in ("recent", "frequent")}


class TestWorkspaceHubAccess(FrappeTestCase):
	def test_named_catalog_and_history_follow_the_session(self):
		self.addCleanup(frappe.set_user, frappe.session.user)
		frappe.set_user("Administrator")
		fixture = seed()
		recent = [
			["Workspaces", fixture.workspace],
			["Form", "Project", fixture.project],
			[fixture.page],
			["Form", "Project", "missing-synthetic-project"],
		]
		frappe.set_user(fixture.reader)
		allowed = get_dashboard(fixture.catalog, recent_routes=recent)
		self.assertEqual(
			_card_labels(allowed),
			{
				"Workspace card",
				"Page card",
				"Page URL card",
				"Project record card",
				"External help",
				"External role card",
			},
		)
		self.assertEqual(len(_history(allowed)["recent"]), 3)
		self.assertEqual(
			[row["route"] for row in _history(allowed)["frequent"]], [fixture.workspace_path]
		)
		self.assertFalse(_history(get_dashboard(fixture.catalog))["recent"])

		frappe.set_user(fixture.other)
		denied = get_dashboard(fixture.catalog, recent_routes=recent)
		self.assertEqual(_card_labels(denied), {"External help"})
		self.assertEqual(_history(denied), {"recent": [], "frequent": []})
		self.assertEqual(sum(row["kind"] == "section" for row in denied["widgets"]), 1)

		frappe.set_user(fixture.reader)
		revoke(fixture.tag)
		revoked = get_dashboard(fixture.catalog, recent_routes=recent)
		self.assertEqual(_card_labels(revoked), {"External help"})
		self.assertEqual(_history(revoked), {"recent": [], "frequent": []})

	def test_target_checks_preserve_request_messages(self):
		access = HubAccess()
		existing_message = {"message": "Existing message"}
		flags = frappe._dict(frappe.flags, mute_messages=False, error_message="Existing error")

		def check_document(target):
			frappe.flags.error_message = "Permission check"
			frappe.msgprint("Permission check")
			return ("/app/project" if target.name == "Project" else None), target

		with (
			patch.object(frappe.local, "message_log", [existing_message]),
			patch.object(frappe.local, "flags", flags),
			patch.object(access, "_document_route", side_effect=check_document),
		):
			self.assertEqual(access.card_route("DocType", "Project"), "/app/project")
			self.assertIsNone(access.card_route("DocType", "User"))
			self.assertEqual(frappe.get_message_log(), [existing_message])
			self.assertFalse(frappe.flags.mute_messages)
			self.assertEqual(frappe.flags.error_message, "Existing error")

	def test_report_routes_and_broken_references(self):
		self.addCleanup(frappe.set_user, frappe.session.user)
		frappe.set_user("Administrator")
		builder = frappe.get_doc(
			doctype="Report",
			report_name="_Test Hub Builder",
			report_type="Report Builder",
			ref_doctype="Project",
			is_standard="No",
		).insert()
		base = frappe.get_doc(
			doctype="Report",
			name="_Test Hub Query",
			report_name="_Test Hub Query",
			report_type="Query Report",
			ref_doctype="Project",
			module="Projects",
			is_standard="No",
		)
		base.db_insert()
		saved = frappe.get_doc(
			doctype="Report",
			report_name="_Test Hub Saved",
			report_type="Custom Report",
			ref_doctype="Project",
			reference_report=base.name,
			is_standard="No",
		).insert()

		access = HubAccess()
		builder_url = "/app/project/view/report/_Test%20Hub%20Builder"
		self.assertEqual(access.card_route("Report", builder.name), builder_url)
		self.assertEqual(access.card_route("URL", builder_url), builder_url)
		self.assertEqual(
			access.history_routes([["List", "Project", "Report", builder.name]], limit=5)[0]["route"],
			builder_url,
		)
		self.assertEqual(access.card_route("Report", saved.name), "/app/query-report/_Test%20Hub%20Saved")
		base.db_set("disabled", 1)
		self.assertIsNone(HubAccess().card_route("Report", saved.name))
		base.db_set({"disabled": 0, "report_type": "Custom Report", "reference_report": saved.name})
		self.assertIsNone(HubAccess().card_route("Report", saved.name))
