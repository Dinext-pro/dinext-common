from functools import partial

import frappe
from frappe.tests.utils import FrappeTestCase

from frappe.modules.utils import get_module_app

from dinext_common import organization_chart as previous_api
from dinext_common.patches.v1_0.add_dinext_portal_module import execute as migrate_portal
from dinext_common.portal import organization_chart
from dinext_common.portal.organization_chart import (
	PAGE,
	SETTINGS,
	Organization,
	Person,
	names,
	parents,
	parse_filters,
	safe_photo,
)


class TestOrganizationChart(FrappeTestCase):
	def setUp(self):
		self.org = Organization.__new__(Organization)
		person = partial(Person, title="Аналитик", image=None, route="/app/employee")
		self.org.people = [
			person("boss", "boss", "Анна Иванова", company="A", branch="", department="D",
				designation="Head", manager=""),
			person("first", "first", "Олег Никитин", company="A", branch="North", department="D1",
				designation="Analyst", manager="boss"),
			person("second", "second", "Вера Сафронова", company="A", branch="South", department="D",
				designation="Analyst", manager="boss"),
			person("third", "third", "Илья Смирнов", company="B", branch="Other", department="E",
				designation="Analyst", manager="hidden"),
		]
		self.org.by_employee = {person.employee: person for person in self.org.people}
		self.org.by_key = {person.key: person for person in self.org.people}
		self.org.dimensions = {
			"company": {"A": {"label": "Альфа"}, "B": {"label": "Бета", "parent": "A"}},
			"branch": {name: {"label": name} for name in ("North", "South", "Other")},
			"department": {
				"D": frappe._dict(label="Управление", company="A"),
				"D1": frappe._dict(label="Отдел", company="A", parent="D"),
				"E": frappe._dict(label="Управление", company="B"),
			},
			"designation": {name: {"label": name} for name in ("Analyst", "Head")},
		}

	def test_metadata_and_compatibility(self):
		self.assertEqual(frappe.get_cached_doc("Page", PAGE).module, "Dinext Portal")
		self.assertEqual(frappe.get_meta(SETTINGS).module, "Dinext Portal")
		self.assertEqual(get_module_app("Dinext Portal"), "dinext_common")
		self.assertEqual(frappe.db.get_value("Module Def", "Dinext Portal", "app_name"), "dinext_common")
		for method in ("get_chart", "get_filter_options", "get_employee_context"):
			self.assertIs(getattr(previous_api, method), getattr(organization_chart, method))

	def test_existing_records_keep_settings_when_moved(self):
		before = frappe.db.get_singles_dict(SETTINGS)
		for doctype, name in (("Page", PAGE), ("DocType", SETTINGS)):
			frappe.db.set_value(doctype, name, "module", "Dinext Common", update_modified=False)
		migrate_portal()
		self.assertEqual(frappe.db.get_value("Page", PAGE, "module"), "Dinext Portal")
		self.assertEqual(frappe.db.get_value("DocType", SETTINGS, "module"), "Dinext Portal")
		self.assertEqual(frappe.db.get_singles_dict(SETTINGS), before)

	def test_or_within_field_and_across_fields(self):
		filters = parse_filters({"branch": ["South", "North"], "designation": ["Analyst"]})
		self.assertEqual([row.key for row in self.org.matching(filters)], ["first", "second"])
		filters["employee"] = {"second", "third"}
		self.assertEqual([row.key for row in self.org.matching(filters)], ["second"])

	def test_department_and_company_use_accessible_descendants(self):
		self.assertEqual([row.key for row in self.org.matching({"department": {"D"}})], ["boss", "first", "second"])
		self.assertEqual([row.key for row in self.org.matching({"company": {"A"}})], ["boss", "first", "second", "third"])

	def test_projection_moves_employee_to_visible_branch(self):
		roots = self.org.tree(
			{"employee": {"first", "second"}}, {"employee", "branch"}, set(),
		)["roots"]
		self.assertEqual([(row["name"], row["children"][0]["key"]) for row in roots],
			[("North", "first"), ("South", "second")])
		self.assertEqual(self.org.tree({}, set(), set())["roots"], [])

	def test_head_uses_directory_key_and_is_scoped_to_its_own_branch(self):
		self.org.by_employee["boss"].key = "public-profile"
		roots = self.org.tree({}, {"branch", "department", "employee"}, set())["roots"]
		self.assertEqual(roots[0]["head_key"], "public-profile")
		self.assertEqual(roots[0]["children"][0]["key"], "public-profile")
		for branch in roots[1:]:
			self.assertNotIn("head_key", branch["children"][0])
		teams = self.org.tree({"employee": {"first"}}, {"department", "employee"}, set())["roots"]
		self.assertNotIn("head_key", teams[0])
		self.assertEqual(teams[0]["counts"], {"employees": 1, "departments": 1})
		self.assertNotIn("head_key", self.org.tree({}, {"department"}, set())["roots"][0])

	def test_ambiguous_and_unreadable_leadership_stays_unassigned(self):
		second = self.org.by_employee["second"]
		second.manager = ""
		third = self.org.by_employee["third"]
		third.company, third.department, third.manager = "A", "D1", "second"
		view = self.org.tree({"employee": {"boss", "first"}}, {"department", "employee"}, set())
		self.assertNotIn("head_key", view["roots"][0])
		self.org.by_employee["boss"].manager = "unavailable"
		second.manager = "boss"
		self.assertFalse(self.org.department_heads(self.org.reporting_links()))

	def test_totals_include_hidden_levels_and_deduplicate_repeated_departments(self):
		company = self.org.tree({}, {"company"}, set())["roots"][0]
		self.assertEqual(company["counts"], {"branches": 3, "departments": 3, "employees": 4})
		view = self.org.tree({"department": {"D"}}, {"company", "branch", "department"}, {"D1"})
		group = view["roots"][0]
		self.assertEqual(group["counts"], {"branches": 2, "departments": 2, "employees": 3})
		north = next(child for child in group["children"] if child["name"] == "North")
		self.assertEqual(north["counts"], {"departments": 2, "employees": 1})
		self.assertEqual(north["children"][0]["counts"], {"departments": 1, "employees": 1})
		self.assertEqual(view["focus_paths"][0][:2], [group["id"], north["id"]])

	def test_nested_teams_limit_structure_to_the_visible_group(self):
		self.org.by_employee["first"].manager = "second"
		roots = self.org.tree({}, {"employee"}, set())["roots"]
		self.assertEqual([root["key"] for root in roots], ["boss", "third"])
		self.assertEqual(roots[0]["counts"], {"reports": 2})
		team = roots[0]["children"][0]
		self.assertEqual(team["key"], "second")
		self.assertEqual(team["counts"], {"reports": 1})
		self.assertEqual(team["children"][0]["key"], "first")
		roots = self.org.tree({}, {"branch", "employee"}, set())["roots"]
		boss = next(root for root in roots if root.get("key") == "boss")
		self.assertEqual(boss["counts"], {"reports": 2})
		self.assertNotIn("children", boss)
		north = next(root for root in roots if root["name"] == "North")
		self.assertEqual(north["children"][0]["key"], "first")
		roots = self.org.tree({"employee": {"first", "boss"}}, {"employee"}, set())["roots"]
		self.assertEqual([root["key"] for root in roots], ["boss", "first"])
		self.assertEqual(roots[0]["counts"], {"reports": 1})

	def test_reporting_cycles_preserve_people_and_valid_children(self):
		self.org.by_employee["boss"].manager = "first"
		self.org.by_employee["third"].manager = "third"
		roots = self.org.tree({}, {"employee"}, set())["roots"]
		self.assertEqual([root["key"] for root in roots], ["boss", "first", "third"])
		self.assertEqual(roots[0]["counts"], {"reports": 1})
		self.assertEqual(roots[0]["children"][0]["key"], "second")
		self.assertNotIn("counts", roots[2])

	def test_reporting_chain_and_level(self):
		first = self.org.by_key["first"]
		self.assertEqual(self.org.card(first)["level"], 2)
		self.assertEqual(self.org.card(first)["manager"], "Анна Иванова")
		self.assertIsNone(self.org.card(self.org.by_key["third"])["level"])
		self.org.by_key["boss"].manager = first.employee
		self.assertIsNone(self.org.card(first)["level"])
		self.assertEqual(parents("x", {"x": {"parent": "y"}, "y": {"parent": "x"}}), ["x", "y"])

	def test_options_scope_matches_other_filters_and_keeps_selected(self):
		options = self.org.options("employee", {"branch": {"North"}}, {"second"}, "")
		self.assertEqual({row["value"] for row in options}, {"first", "second"})
		self.assertEqual(self.org.options("employee", {"branch": {"North"}}, set(), "смир"), [])
		self.assertEqual(self.org.options("branch", {"designation": {"Head"}}, set(), ""), [])

	def test_inputs_and_images_allow_only_expected_types(self):
		with self.assertRaises(frappe.ValidationError):
			parse_filters({"unknown": ["x"]})
		with self.assertRaises(frappe.ValidationError):
			names([{"name": "x"}])
		self.assertEqual(safe_photo("/files/profile.png"), "/files/profile.png")
		self.assertIsNone(safe_photo("https://cdn.example.invalid/profile.png"))
		self.assertIsNone(safe_photo("/files/%2e%2e/private/files/profile.png"))
