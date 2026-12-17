from datetime import date
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.portal.cabinets import data, widgets
from dinext_common.portal.cabinets.migration import stock
from dinext_common.portal.cabinets.registry import CABINET, TEAM, provider


class TestPortalCabinets(FrappeTestCase):
	def test_configuration_has_stable_independent_widgets(self):
		pages = provider()["pages"]
		for name in (CABINET, TEAM):
			page = pages[name]
			self.assertEqual(page["workspace"]["module"], "Dinext Portal")
			keys = [item["id"] for item in page["widgets"]]
			self.assertEqual(len(keys), len(set(keys)))
			self.assertTrue(page["workspace"]["roles"])

	def test_earnings_are_bound_to_the_employee_year_and_currency(self):
		employee = frappe._dict(name="E-Own")
		rows = [
			frappe._dict(currency="RUB", start_date=date(2026, 1, 1), gross_pay=1250),
			frappe._dict(currency="RUB", start_date=date(2026, 3, 1), gross_pay=750),
			frappe._dict(currency="EUR", start_date=date(2026, 12, 1), gross_pay=900),
		]
		with (
			patch.object(widgets, "actor", return_value=employee),
			patch.object(
				data,
				"read",
				return_value=rows,
			) as read,
			patch.object(widgets, "list_link"),
		):
			widget = widgets.earnings(CABINET, {"year": 2026, "employee": "E-Other"})
		filters = read.call_args.args[2]
		self.assertEqual(filters["employee"], "E-Own")
		self.assertEqual(filters["docstatus"], 1)
		self.assertEqual(filters["start_date"], ["between", ["2026-01-01", "2026-12-31"]])
		self.assertEqual(
			widget["currencies"],
			[
				{"currency": "EUR", "amounts": [0, 0, 0, 900]},
				{"currency": "RUB", "amounts": [2000, 0, 0, 0]},
			],
		)

	def test_team_walk_filters_output_using_permissions_and_handles_a_cycle(self):
		graph = {
			"manager": ["direct", "hidden"],
			"direct": ["former", "manager"],
			"hidden": ["indirect"],
			"indirect": [],
			"former": [],
		}

		def children(doctype, *, filters, pluck):
			self.assertEqual((doctype, pluck), ("Employee", "name"))
			return [child for parent in filters["reports_to"][1] for child in graph[parent]]

		def read(doctype, fields, filters):
			self.assertEqual(doctype, "Employee")
			self.assertEqual(filters["status"], "Active")
			self.assertEqual(set(filters["name"][1]), {"direct", "former", "hidden", "indirect"})
			return [frappe._dict(name=name) for name in ("direct", "indirect")]

		with (
			patch.object(frappe, "get_all", side_effect=children),
			patch.object(data, "read", side_effect=read),
		):
			result = data.team_members(str(uuid4()), "manager")
		self.assertEqual(set(result), {"direct", "indirect"})

	def test_leave_timeline_deduplicates_linked_plans_and_groups_by_employee(self):
		employee = frappe._dict(employee_name="Елена Морозова")
		common = frappe._dict(employee="E-001", from_date=date(2026, 12, 1), to_date=date(2026, 12, 7))
		approved = frappe._dict(common, name="Leave-01")
		mirror = frappe._dict(common, name="Plan-01", source_leave="Leave-01")
		planned = frappe._dict(
			common, name="Plan-02", from_date=date(2026, 12, 13), to_date=date(2026, 12, 17)
		)
		plan = frappe._dict(
			name="Staff Leave Plan",
			get_field=lambda key: frappe._dict(
				fieldtype="Link",
				options="Leave Application",
			),
		)
		with (
			patch.object(data, "plan_type", return_value=plan),
			patch.object(
				data,
				"read",
				side_effect=[[approved], [mirror, planned]],
			),
		):
			rows = data.leave_rows({"E-001": employee}, date(2026, 12, 1), date(2026, 12, 31))
		self.assertEqual([row["label"] for row in rows], [employee.employee_name])
		self.assertEqual([period["kind"] for period in rows[0]["periods"]], ["approved", "planned"])
		self.assertEqual(rows[0]["periods"][0]["route"], ["Form", "Leave Application", "Leave-01"])
		self.assertEqual(
			data.timeline_window({"range": "weeks", "start": "2026-12-06"}),
			("weeks", date(2026, 11, 30), date(2026, 12, 27)),
		)

	def test_goal_adapter_binds_the_installed_owner_link(self):
		members = {"E-001": frappe._dict(user_id="employee@example.invalid", employee_name="Елена Морозова")}
		for field, link, label, value in (
			("goal_owner", "User", "subject", members["E-001"].user_id),
			("employee", "Employee", "goal_name", "E-001"),
		):
			meta = frappe._dict(
				get_field=lambda key: frappe._dict(fieldtype="Link", options=link) if key == field else None,
				has_field=lambda key: key in (label, "progress"),
			)
			with (
				patch.object(frappe.db, "exists", return_value=True),
				patch.object(
					frappe,
					"get_meta",
					return_value=meta,
				),
				patch.object(
					data,
					"read",
					return_value=[
						frappe._dict({"name": "Goal-01", "progress": 36, field: value, label: "Useful work"}),
					],
				) as read,
			):
				result, filters = data.goal_summary(members, 5)
			self.assertEqual(filters, {field: ["in", [value]]})
			self.assertEqual(read.call_args.args[2], filters)
			self.assertEqual(result[0]["progress"], 36)

	def test_legacy_selection_preserves_customized_native_blocks(self):
		old = {"id": "p-01", "type": "header", "data": {"text": "Отпуск"}}
		self.assertTrue(stock(old, ["Отпуск"], "Личный обзор"))
		old["data"]["text"] = "Мой заголовок"
		self.assertFalse(stock(old, ["Отпуск"], "Личный обзор"))

	def test_missing_helpdesk_has_a_widget_state(self):
		with (
			patch.object(widgets, "actor", return_value=frappe._dict(name="E-Own")),
			patch.object(
				frappe.db,
				"exists",
				return_value=False,
			),
		):
			self.assertEqual(widgets.helpdesk_tickets(CABINET, {}), {"unavailable": "helpdesk"})


class TestCorporatePortalSettings(FrappeTestCase):
	def test_workspace_and_settings_navigation_share_the_registered_target(self):
		from dinext_common.portal.settings_workspace import PORTAL, provider

		definition = provider()
		workspace = definition["pages"][PORTAL]["workspace"]
		self.assertEqual(workspace["parent_page"], "Settings")
		self.assertEqual({entry["role"] for entry in workspace["roles"]}, {"System Manager", "Workspace Manager"})
		self.assertEqual(definition["sources"]["Settings"]["items"][0]["target"], PORTAL)

	def test_optional_cards_and_metrics_follow_access(self):
		from dinext_common.portal.settings_workspace import controls, sections

		with patch.object(frappe.db, "exists", return_value=False):
			self.assertFalse(any(row["section"] == "Analytics" for row in sections()))
		with patch.object(frappe.db, "exists", return_value=True), patch.object(frappe, "get_roles", return_value=["Employee"]):
			self.assertEqual(controls(), [])
			for row in sections():
				if row["section"] in ("Employee Events", "Analytics", "Reports"):
					self.assertEqual(row["required_role"], "System Manager")
