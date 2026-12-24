import sys
from datetime import date
from json import loads
from types import ModuleType
from unittest.mock import Mock, patch
from uuid import uuid4

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.dinext_dashboard.composition import overlay
from dinext_common.dinext_dashboard.registry import Registry
from dinext_common.portal import staff_records
from dinext_common.portal.cabinets import data, widgets
from dinext_common.portal.cabinets.migration import stock
from dinext_common.portal.cabinets.registry import CABINET, TEAM, provider


class TestPortalCabinets(FrappeTestCase):
	def test_team_leave_calendar_uses_a_readable_leave_application_view(self):
		cases = (
			(None, None, False, "default"),
			("default", None, False, "default"),
			("Saved View", "Leave Application", True, "Saved View"),
			("Saved View", "Leave Application", False, "default"),
			("Saved View", "Event", True, "default"),
			("Deleted View", None, False, "default"),
		)
		with (
			patch.object(widgets, "actor", return_value=frappe._dict(name="EMP-LEAD")),
			patch.object(widgets, "team", return_value={"EMP-REPORT": {}}) as members,
			patch.object(data, "leave_rows", return_value=[]),
			patch.object(staff_records, "enabled", return_value=True),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(frappe.db, "get_value") as reference,
			patch.object(frappe, "has_permission") as permission,
		):
			for name, doctype, readable, expected in cases:
				with self.subTest(name=name, doctype=doctype, readable=readable):
					reference.return_value = doctype
					permission.side_effect = (
						lambda dt, *_args, allowed=readable, **_kwargs: dt == "Leave Application" or allowed
					)
					link = widgets.team_leave(TEAM, {"year": 2027, "calendar_view": name})["schedule_link"]
					self.assertEqual(link["parts"], ["List", "Leave Application", "Calendar", expected])
					self.assertEqual(link["filters"], {"employee": ["in", ["EMP-REPORT"]]})

			permission.side_effect = None
			permission.return_value = False
			self.assertIsNone(widgets.team_leave(TEAM, {"year": 2027})["schedule_link"])
			permission.return_value = True
			members.return_value = {}
			self.assertIsNone(widgets.team_leave(TEAM, {"year": 2027})["schedule_link"])

	def test_configuration_has_stable_independent_widgets(self):
		config = provider()
		pages = config["pages"]
		for name in (CABINET, TEAM):
			page = pages[name]
			self.assertEqual(page["workspace"]["module"], "Dinext Portal")
			keys = [item["id"] for item in page["widgets"]]
			self.assertEqual(len(keys), len(set(keys)))
			self.assertTrue(page["workspace"]["roles"])
			self.assertFalse(set(keys) & config["presets"].keys())
		self.assertEqual(set(config["presets"]), {"cabinet-payroll", "team-approvals-link", "team-calendar"})
		self.assertEqual(loads(pages[CABINET]["catalog_defaults"]["portal_energy"]["options"]), {"weeks": 4})
		self.assertEqual(
			loads(pages[TEAM]["catalog_defaults"]["portal_team_leave"]["options"]), {"range": "weeks"}
		)

	def test_standard_positions_only_move_available_cards_before_saved_overrides(self):
		config = provider()
		registry = Registry(patches=config["patches"])
		for name in (CABINET, TEAM):
			defaults = config["pages"][name]["widgets"]
			stock = registry.apply(name, defaults)
			self.assertEqual(set(stock), {widget["id"] for widget in defaults})
			optional = [
				{"id": op["id"], "title": "Provider title"}
				for op in registry.patches
				if op["page"] == name and op["id"] not in stock
			]
			placed = registry.apply(name, defaults + optional)
			occupied = set()
			for tile in placed.values():
				self.assertLessEqual(tile["x"] + tile["w"], 12)
				for x in range(tile["x"], tile["x"] + tile["w"]):
					for y in range(tile["y"], tile["y"] + tile["h"]):
						self.assertNotIn((x, y), occupied, tile["id"])
						occupied.add((x, y))
			key = optional[0]["id"]
			shared = overlay(placed, {key: {"x": 2, "w": 4}})
			personal = overlay(shared, {key: {"x": 3}})
			self.assertEqual(
				(personal[key]["x"], personal[key]["w"], personal[key]["title"]), (3, 4, "Provider title")
			)

	def test_profile_exposes_only_the_current_readable_employee(self):
		employee = frappe._dict(
			name="EMP-OWN",
			employee_name="Елена Морозова",
			designation="Специалист",
			department=None,
			company=None,
		)
		for allowed in (True, False):
			with (
				patch.object(widgets, "actor", return_value=employee),
				patch.object(frappe, "has_permission", return_value=allowed) as permission,
			):
				profile = widgets.personal_profile(CABINET, {"employee": "EMP-OTHER"})
			permission.assert_called_once_with("Employee", "read", doc="EMP-OWN")
			self.assertEqual(profile["employee"], "EMP-OWN" if allowed else None)
			self.assertEqual(profile["name"], employee.employee_name)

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
			name="Example Leave Plan",
			get_field=lambda key: frappe._dict(
				fieldtype="Link",
				options="Leave Application",
			),
		)
		with (
			patch.object(data, "plan_type", return_value=plan),
			patch.object(data, "employee_photos", return_value={"E-001": "/files/portrait.png"}),
			patch.object(
				data,
				"read",
				side_effect=[[approved], [mirror, planned]],
			),
		):
			rows = data.leave_rows(
				{"E-001": employee},
				date(2026, 12, 1),
				date(2026, 12, 31),
				configured_plan=plan.name,
			)
		self.assertEqual([row["label"] for row in rows], [employee.employee_name])
		self.assertEqual(rows[0]["photo"], "/files/portrait.png")
		self.assertEqual([period["kind"] for period in rows[0]["periods"]], ["approved", "planned"])
		self.assertEqual(rows[0]["periods"][0]["route"], ["Form", "Leave Application", "Leave-01"])
		self.assertEqual(
			data.timeline_window({"range": "weeks", "start": "2026-12-06"}),
			("weeks", date(2026, 11, 30), date(2026, 12, 27)),
		)

	def test_optional_site_sources_require_explicit_settings(self):
		with (
			patch.object(widgets, "actor", return_value=frappe._dict(name="E-Own")),
			patch.object(widgets.HubAccess, "card_route", return_value="/app/site-catalog") as route,
			patch.object(frappe.db, "exists", return_value=False) as exists,
		):
			self.assertIsNone(data.plan_type())
			exists.assert_not_called()
			self.assertEqual(widgets.portal_action(CABINET, {"action": "catalog"}), {"link": None})
			route.assert_not_called()
			self.assertEqual(
				widgets.portal_action(CABINET, {"action": "catalog", "catalog_workspace": "Site Catalog"})[
					"link"
				]["url"],
				"/app/site-catalog",
			)
			route.assert_called_once_with("Workspace", "Site Catalog")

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
				patch.object(data, "employee_photos", return_value={"E-001": "/files/portrait.png"}),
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
			self.assertEqual(result[0]["photo"], "/files/portrait.png")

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

	def test_ticket_colors_use_readable_status_metadata(self):
		helpdesk_utils = ModuleType("helpdesk.utils")
		helpdesk_utils.is_agent = Mock(return_value=False)
		tickets = [
			frappe._dict(name="1", subject="First", status="Custom", creation=None),
			frappe._dict(name="2", subject="Second", status="Custom", creation=None),
			frappe._dict(name="3", subject="Third", status="No color", creation=None),
		]
		with (
			patch.object(widgets, "actor", return_value=frappe._dict(name="E-Own")),
			patch.object(frappe, "get_installed_apps", return_value=["helpdesk"]),
			patch.dict(sys.modules, {helpdesk_utils.__name__: helpdesk_utils}),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(widgets, "_", side_effect=lambda value, **kwargs: value),
			patch.object(
				data, "read", side_effect=[tickets, [frappe._dict(name="Custom", color="Teal")]]
			) as read,
		):
			result = widgets.helpdesk_tickets(CABINET, {"items": 2})
		helpdesk_utils.is_agent.assert_called_once_with()
		self.assertEqual(read.call_args_list[0].args[2], {"raised_by": frappe.session.user})
		read.assert_called_with(
			"HD Ticket Status", ["name", "color"], {"name": ["in", ["Custom", "No color"]]}
		)
		self.assertEqual(
			result["status_groups"],
			[
				{"value": "Custom", "label": "Custom", "count": 2, "color": "Teal"},
				{"value": "No color", "label": "No color", "count": 1, "color": None},
			],
		)
		self.assertEqual(result["statuses"], {"Custom": 2, "No color": 1})
		self.assertEqual([ticket["color"] for ticket in result["items"]], ["Teal", "Teal"])

	def test_saved_ticket_filters_and_temporary_status_apply_before_the_limit(self):
		helpdesk_utils = ModuleType("helpdesk.utils")
		helpdesk_utils.is_agent = Mock(return_value=False)
		tickets = [
			frappe._dict(name="new", subject="New", status="Custom A"),
			frappe._dict(name="old", subject="Old", status="Custom B"),
		]
		with (
			patch.object(widgets, "actor", return_value=frappe._dict(name="E-Own")),
			patch.object(frappe, "get_installed_apps", return_value=["helpdesk"]),
			patch.dict(sys.modules, {helpdesk_utils.__name__: helpdesk_utils}),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(data, "read", side_effect=[tickets, []]) as read,
		):
			result = widgets.helpdesk_tickets(CABINET, {
				"statuses": ["Custom A", "Custom B"], "priorities": ["Custom priority"],
				"active_status": "Custom B", "items": 1,
			})
		self.assertEqual(read.call_args_list[0].args[2], {
			"raised_by": frappe.session.user,
			"status": ["in", ["Custom A", "Custom B"]],
			"priority": ["in", ["Custom priority"]],
		})
		self.assertEqual(result["active_status"], "Custom B")
		self.assertEqual([(g["value"], g["count"]) for g in result["status_groups"]], [("Custom A", 1), ("Custom B", 1)])
		self.assertEqual([row["name"] for row in result["items"]], ["old"])


class TestOptionalCatalog(FrappeTestCase):
	def test_only_configured_catalog_links_remain(self):
		from dinext_common.portal.cabinets.retain_catalog_links import KEY, retained

		self.assertNotIn(KEY, [item["id"] for item in provider()["pages"][CABINET]["widgets"]])
		for value in (None, {}, {"removed": True}, {"disabled": True}, {"preset": "custom"}):
			self.assertIsNone(retained(value))
		custom = retained(
			{"x": 1, "title": "Support", "options": '{"action":"catalog","catalog_workspace":"Help"}'}
		)
		self.assertEqual(custom["kind"], "portal_action")
		self.assertEqual(custom["x"], 1)
		self.assertIn("Help", custom["options"])
		self.assertEqual(retained(custom), custom)

	def test_personal_overrides_inherit_the_preserved_shared_link(self):
		import json

		from dinext_common.portal.cabinets import retain_catalog_links as patcher

		def row(scope, delta):
			return frappe._dict(
				name=scope,
				scope_user=scope,
				definition=json.dumps({"widgets": {patcher.KEY: delta}, "version": 2}),
			)

		shared = row("*", {"title": "Requests"})
		personal = row("reader", {"x": 0})
		with (
			patch.object(patcher.layouts, "get_layout", return_value=shared) as base,
			patch.object(frappe, "get_all", return_value=[personal, shared]) as layouts,
			patch.object(frappe.db, "set_value") as write,
		):
			patcher.execute()
			self.assertEqual(write.call_count, 1)
			self.assertEqual(write.call_args.args[1], "*")
			self.assertEqual(json.loads(write.call_args.args[3])["widgets"][patcher.KEY]["title"], "Requests")
			base.return_value = None
			layouts.return_value = [personal]
			patcher.execute()
			self.assertEqual(write.call_args.args[1], "reader")
			self.assertEqual(json.loads(write.call_args.args[3])["widgets"][patcher.KEY]["x"], 0)
