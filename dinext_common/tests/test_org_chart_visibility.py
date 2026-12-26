"""Access boundaries shared by the tree, suggestions, employee details and specialist widgets."""

import json
from itertools import combinations
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_common.portal import chart_levels, employee_appointments, employee_events
from dinext_common.portal import organization_chart as chart
from dinext_common.portal.cabinets.registry import provider


class TestOrgChartVisibility(FrappeTestCase):
	def test_closed_parent_is_not_traversed_or_counted(self):
		dept = frappe._dict(name="Team", company="A", department_name="Team", parent_department="Private")
		dept.has_permission = lambda _: True
		parent = frappe._dict(name="Private", company="A", department_name="Secret", parent_department="Other")
		parent.has_permission = lambda _: False
		with (
			patch.object(frappe, "only_has_select_perm", return_value=False),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(chart, "get_permitted_fields", return_value=["department_name", "parent_department"]),
			patch.object(frappe, "get_list", side_effect=[["Team"], ["Private"]]) as listed,
			patch.object(frappe, "get_cached_doc", side_effect=[dept, parent]),
		):
			result = chart.linked_dimensions("department", {"Team"}, {"A"}, set())
		self.assertEqual(list(result), ["Team"])
		self.assertEqual(chart.parents("Team", result), ["Team"])
		self.assertEqual(listed.call_count, 2)

	def test_select_only_respects_field_and_list_permissions(self):
		doc = frappe._dict(name="Team", company="A", department_name="Secret", parent_department="Hidden")
		doc.has_permission = lambda ptype: ptype == "select"
		with (
			patch.object(frappe, "only_has_select_perm", return_value=True),
			patch.object(frappe, "has_permission", side_effect=lambda dt, ptype: ptype == "select"),
			patch.object(chart, "get_permitted_fields", return_value=["name"]),
			patch.object(frappe, "get_list", return_value=["Team"]) as listed,
			patch.object(frappe, "get_cached_doc", return_value=doc),
		):
			result = chart.linked_dimensions("department", {"Team", "Blocked"}, {"A"}, set())
		self.assertEqual(list(result), ["Team"])
		self.assertEqual(result["Team"].label, "Team")
		self.assertIsNone(result["Team"].parent)
		self.assertEqual(listed.call_count, 1)

	def test_standard_profile_cannot_supply_a_hidden_reporting_field(self):
		row = frappe._dict(doctype="Employee", name="A", employee_name="Reader", reports_to="Hidden",
			company="Company", branch="Private", designation="Visible title")
		with (
			patch.object(frappe, "get_single", return_value=frappe._dict()),
			patch.object(chart, "readable_records", return_value=[row]),
			patch.object(chart, "readable_fields", return_value={"employee_name", "company", "designation"}),
		):
			person, = chart.organization_records(companies={"Company"})
		self.assertEqual(person.title, "Visible title")
		self.assertIsNone(person.manager)
		self.assertIsNone(person.branch)

	def test_public_directory_does_not_inherit_private_hr_fields(self):
		settings = frappe._dict(directory_doctype="Directory", employee_link_field="employee",
			display_name_field="title", designation_field="job", photo_field="picture")
		doc = frappe._dict(doctype="Directory", name="public", title="Visible", employee="HR", job="Analyst")
		employee = frappe._dict(name="HR", company="A", department="Restricted", reports_to="Secret")
		with (
			patch.object(frappe, "get_single", return_value=settings),
			patch.object(chart, "directory_source", return_value="Directory"),
			patch.object(chart, "readable_fields", side_effect=[{"title", "job"}, {"department", "reports_to"}]),
			patch.object(chart, "readable_records", side_effect=[[doc], []]),
			patch.object(chart, "get_user_permissions", return_value={}),
			patch.object(frappe, "get_all", return_value=[employee]) as active,
		):
			person, = chart.organization_records(companies={"A"})
		self.assertEqual(active.call_args.kwargs["fields"], ["company", "name"])
		self.assertEqual((person.key, person.name, person.title), ("public", "Visible", "Analyst"))
		self.assertIsNone(person.department)
		self.assertIsNone(person.manager)
		self.assertNotIn("HR", person.route)

	def test_inaccessible_groups_cannot_match_or_leak_into_hidden_level_counts(self):
		person = chart.Person("card", "emp", "Reader", "Analyst", None, "A", "Private", "Secret",
			"Title", None, "/app/employee/card")
		with (
			patch.object(chart, "check_page"),
			patch.object(frappe, "get_list", return_value=["A"]),
			patch.object(chart, "organization_records", return_value=[person]),
			patch.object(frappe, "get_single", return_value=frappe._dict()),
			patch.object(chart, "get_user_permissions", return_value={}),
			patch.object(chart, "linked_dimensions", side_effect=[{"A": {"label": "A"}}, {}, {}, {}]),
		):
			org = chart.Organization()
		for field, key in (("branch", "Private"), ("department", "Secret"), ("designation", "Title")):
			self.assertEqual(org.options(field, {}, {key}, ""), [])
			self.assertEqual(list(org.matching({field: {key}})), [])
		for n in range(1, 5):
			for levels in combinations(chart.ORG_TYPES, n):
				answer = org.tree({}, set(levels), {"Secret"})
				self.assertNotIn("Secret", json.dumps(answer))
				self.assertNotIn("Private", json.dumps(answer))
				self.assertEqual(answer["focus_paths"], [])
				if "company" in levels:
					self.assertEqual(answer["roots"][0]["counts"], {"employees": 1, "departments": 0, "branches": 0})
				self.assertEqual("employee:card" in json.dumps(answer), "employee" in levels)


class TestChartLevelSettings(FrappeTestCase):
	def test_only_the_three_specialist_widgets_offer_levels(self):
		types = provider()["types"]
		levels = {
			kind: field for kind, spec in types.items()
			for field in spec.get("fields", []) if field["fieldname"] == "node_types"
		}
		self.assertEqual(set(levels), {"portal_team_directory", "portal_new_colleagues", "portal_new_appointments"})
		for field in levels.values():
			self.assertEqual(field["fieldtype"], "MultiSelectList")
			self.assertEqual(field["default"], list(chart.ORG_TYPES))
			self.assertEqual([row["value"] for row in field["options"]], list(chart.ORG_TYPES))

	def test_independent_settings_and_person_link(self):
		for kind, validate in (
			("portal_new_colleagues", employee_events.validate_settings),
			("portal_new_appointments", employee_appointments.validate_settings),
		):
			def save(levels):
				return json.loads(validate({"options": "{}"}, {"kind": kind},
					{"options": json.dumps({"node_types": levels})}))

			options = save(["department", "company", "company"])
			self.assertEqual(options["node_types"], ["company", "department"])
			self.assertEqual(chart_levels.person_items([], options),
				{"items": [], "node_types": ["company", "department", "employee"]})
			self.assertEqual(options["node_types"], ["company", "department"])
			self.assertEqual(save([])["node_types"], list(chart.ORG_TYPES))
			with self.assertRaises(frappe.ValidationError):
				save(["unknown"])
		with self.assertRaises(frappe.PermissionError):
			employee_events.validate_settings({"options": "{}"}, {"kind": "portal_anniversaries"},
				{"options": '{"node_types":["employee"]}'})

	def test_team_route_defaults_and_custom_levels(self):
		route = "/app/dinext-org-chart"
		self.assertIsNone(chart_levels.team_url(None, {"node_types": ["branch"]}))
		for options in ({}, {"node_types": []}, {"node_types": list(chart.ORG_TYPES)}):
			self.assertEqual(chart_levels.team_url(route, options), route)
		url = chart_levels.team_url(route, {"node_types": ["employee", "branch"]})
		self.assertEqual(json.loads(parse_qs(urlsplit(url).query)["node_types"][0]), ["branch", "employee"])
