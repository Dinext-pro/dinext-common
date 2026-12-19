# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

import csv
import json
import re
from pathlib import Path
from unittest.mock import PropertyMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import random_string

from dinext_common.dinext_dashboard.providers.access import HubAccess
from dinext_common.dinext_dashboard.providers.lists import (
	build_section_personal_lists,
	parse_attention_filter,
	parse_list_filter,
)
from dinext_common.dinext_dashboard.providers.navigation import SETTINGS_CONFIGURATION, settings_cards
from dinext_common.dinext_dashboard.registry import enabled_pages, registry
from dinext_common.setup.workspace import (
	DINEXT_DOCUMENTATION_CARD,
	DINEXT_WORKSPACE,
	MY_APPROVALS_WORKSPACE,
	SETTINGS_CHILDREN,
	SETTINGS_ROLES,
	SETTINGS_WORKSPACE,
	configure_workspace_menu,
	filter_workspace_navigation,
	get_settings_children,
	get_workspace_sidebar_items,
	omit_replaced_workspaces,
	set_default_workspace_for_new_user,
)


class TestDinextWorkspaceMenu(FrappeTestCase):
	def test_workspace_target_permission_is_applied_to_desk_navigation(self):
		pages = [
			{"name": "First workspace", "title": "First workspace", "public": 1},
			{"name": "Closed workspace", "title": "Closed workspace", "public": 1},
			{"name": "Last workspace", "title": "Last workspace", "public": 1},
		]

		def check(target, operation):
			self.assertEqual(operation, "open")
			self.assertEqual(target.kind, "Workspace")
			if target.name == "Closed workspace":
				return False

		with patch.object(HubAccess, "_checks", new_callable=PropertyMock, return_value=[check]):
			self.assertEqual(filter_workspace_navigation(pages), [pages[0], pages[2]])
			with patch("frappe.desk.desktop.get_workspace_sidebar_items", return_value={"pages": pages}):
				self.assertEqual(get_workspace_sidebar_items()["pages"], [pages[0], pages[2]])
			access = HubAccess({row["name"]: frappe._dict(row) for row in pages})
			with patch("frappe.has_permission", return_value=True):
				self.assertIsNone(access.card_route("Workspace", "Closed workspace"))
				self.assertEqual(access.card_route("Workspace", "First workspace"), "/app/first-workspace")

	def test_configure_ensures_roots_hides_standard_and_nests_children(self):
		configure_workspace_menu()

		for name in (DINEXT_WORKSPACE, SETTINGS_WORKSPACE):
			self.assertTrue(frappe.db.exists("Workspace", name))
			ws = frappe.db.get_value(
				"Workspace",
				name,
				["public", "is_hidden", "parent_page", "module", "for_user"],
				as_dict=True,
			)
			self.assertEqual(ws.public, 1)
			self.assertEqual(ws.is_hidden, 0)
			self.assertEqual(ws.parent_page or "", "")
			self.assertEqual(ws.module, "Dinext Common")
			self.assertEqual(ws.for_user or "", "")

		for name in SETTINGS_CHILDREN:
			if not frappe.db.exists("Workspace", name):
				continue
			ws = frappe.db.get_value(
				"Workspace",
				name,
				["parent_page", "is_hidden", "public"],
				as_dict=True,
			)
			self.assertEqual(ws.parent_page, SETTINGS_WORKSPACE)
			self.assertEqual(ws.is_hidden, 0)
			self.assertEqual(ws.public, 1)

		dinext_modules = set(
			frappe.get_all(
				"Module Def",
				filters={"app_name": ["like", "dinext_%"]},
				pluck="name",
			)
		)
		workspaces = frappe.get_all(
			"Workspace",
			filters={"public": 1},
			fields=["name", "module", "is_hidden", "for_user"],
		)
		enabled = enabled_pages()
		for ws in workspaces:
			if ws.for_user or ws.name in (
				DINEXT_WORKSPACE,
				MY_APPROVALS_WORKSPACE,
				*enabled,
				SETTINGS_WORKSPACE,
				*get_settings_children(),
			):
				continue

			if ws.module in dinext_modules:
				continue

			self.assertEqual(
				ws.is_hidden,
				1,
				msg=f"public non-Dinext workspace {ws.name!r} must be hidden",
			)

	def test_get_settings_children_unions_hook_and_keeps_builtins(self):
		from unittest.mock import patch

		original = frappe.get_hooks

		def fake_hooks(hook=None, default="_unset"):
			if hook == "dinext_settings_workspace_children":
				return ["Raven"]
			if default != "_unset":
				return original(hook, default)
			return original(hook)

		with patch("frappe.get_hooks", side_effect=fake_hooks):
			children = get_settings_children()
		self.assertEqual(children[: len(SETTINGS_CHILDREN)], SETTINGS_CHILDREN)
		self.assertIn("Raven", children)
		for name in SETTINGS_CHILDREN:
			self.assertIn(name, children)

	def test_hook_registered_raven_is_settings_child_unregistered_is_hidden(self):
		if not frappe.db.exists("Workspace", "Raven"):
			self.skipTest("Desk Workspace Raven is not installed")
		from unittest.mock import patch

		original = frappe.get_hooks

		def hooks_with_raven(hook=None, default="_unset"):
			if hook == "dinext_settings_workspace_children":
				return ["Raven"]
			if default != "_unset":
				return original(hook, default)
			return original(hook)

		def hooks_without_raven(hook=None, default="_unset"):
			if hook == "dinext_settings_workspace_children":
				return []
			if default != "_unset":
				return original(hook, default)
			return original(hook)

		with patch("frappe.get_hooks", side_effect=hooks_with_raven):
			configure_workspace_menu()
		ws = frappe.db.get_value(
			"Workspace",
			"Raven",
			["parent_page", "is_hidden", "public"],
			as_dict=True,
		)
		self.assertEqual(ws.parent_page, SETTINGS_WORKSPACE)
		self.assertEqual(ws.is_hidden, 0)
		self.assertEqual(ws.public, 1)
		for name in SETTINGS_CHILDREN:
			if not frappe.db.exists("Workspace", name):
				continue
			child = frappe.db.get_value(
				"Workspace",
				name,
				["parent_page", "is_hidden", "public"],
				as_dict=True,
			)
			self.assertEqual(child.parent_page, SETTINGS_WORKSPACE)
			self.assertEqual(child.is_hidden, 0)
			self.assertEqual(child.public, 1)

		with patch("frappe.get_hooks", side_effect=hooks_without_raven):
			configure_workspace_menu()
		self.assertEqual(frappe.db.get_value("Workspace", "Raven", "is_hidden"), 1)

	def test_omit_replaced_workspaces_drops_home(self):
		pages = omit_replaced_workspaces(
			[
				{"name": "Home", "title": "Home"},
				{"name": "Dinext", "title": "Dinext"},
				{"name": "Settings", "title": "Settings"},
			]
		)
		self.assertEqual([page["name"] for page in pages], ["Dinext", "Settings"])

	def test_sidebar_wrapper_omits_home(self):
		from unittest.mock import patch

		payload = {
			"pages": [
				{"name": "Home", "title": "Home"},
				{"name": DINEXT_WORKSPACE, "title": DINEXT_WORKSPACE},
			],
			"has_access": True,
		}
		with patch("frappe.desk.desktop.get_workspace_sidebar_items", return_value=payload):
			result = get_workspace_sidebar_items()
		names = {page["name"] for page in result["pages"]}
		self.assertNotIn("Home", names)
		self.assertIn(DINEXT_WORKSPACE, names)

	def test_configure_keeps_home_hidden_in_database(self):
		configure_workspace_menu()
		if not frappe.db.exists("Workspace", "Home"):
			self.skipTest("ERPNext Home workspace is not installed")
		ws = frappe.db.get_value(
			"Workspace",
			"Home",
			["name", "title", "is_hidden"],
			as_dict=True,
		)
		self.assertEqual(ws.name, "Home")
		self.assertEqual(ws.title, "Home")
		self.assertEqual(ws.is_hidden, 1)

	def test_home_slug_redirects_to_dinext(self):
		path = Path(frappe.get_app_path("dinext_common")) / "public" / "js" / "workspace_slug_redirects.js"
		script = path.read_text()
		self.assertIn('const HOME_TARGET = "dinext"', script)
		self.assertIn("home: HOME_TARGET", script)
		self.assertIn('Home: "Dinext"', script)
		self.assertIn("is_replaced_home_path", script)
		self.assertIn("function can_set_route", script)
		self.assertIn('location.replace("/app/" + HOME_TARGET)', script)
		self.assertIn('String(parts[1] || "").toLowerCase() === "home"', script)
		self.assertIn('String(parts[1] || "").toLowerCase() === "workspaces"', script)
		self.assertIn('String(parts[2] || "").toLowerCase() === "home"', script)
		self.assertIn('if (current === "home")', script)
		self.assertIn("return HOME_TARGET;", script)
		home_block = script.split("function resolve_slug")[1].split("function fix_local_storage")[0]
		self.assertIn('current === "home"', home_block)
		self.assertNotIn("slug_exists(en)", home_block.split("const en = SLUG_REDIRECTS")[0])
		self.assertIn("alias_home_workspace", script)
		self.assertIn("frappe.workspaces.home = frappe.workspaces[HOME_TARGET]", script)
		self.assertIn("bind_router", script)
		self.assertIn('jQuery(document).on("app_ready", on_ready)', script)
		sync_block = script.split("function sync()")[1].split("let router_bound")[0]
		self.assertIn("apply_route(target)", sync_block)
		self.assertIn("can_set_route()", sync_block)
		self.assertIn("frappe.route_flags.replace_route = true", script)
		self.assertIn("frappe.set_route(target_slug)", script)
		self.assertIn("!is_replaced_home_path(location.pathname)", script)
		early = script.split("function frappe_slug")[0]
		self.assertIn("!can_set_route()", early)
		self.assertIn('location.replace("/app/" + HOME_TARGET)', early)

	def test_configure_is_idempotent(self):
		configure_workspace_menu()
		configure_workspace_menu()

		self.assertEqual(
			frappe.db.get_value("Workspace", SETTINGS_WORKSPACE, "parent_page") or "",
			"",
		)
		if frappe.db.exists("Workspace", "Tools"):
			self.assertEqual(
				frappe.db.get_value("Workspace", "Tools", "parent_page"),
				SETTINGS_WORKSPACE,
			)

	def test_new_user_gets_default_workspace(self):
		configure_workspace_menu()
		email = f"ws-menu-{random_string(8).lower()}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Workspace",
				"last_name": "Menu",
				"send_welcome_email": 0,
				"user_type": "System User",
			}
		)
		user.insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("User", user.name, force=True, ignore_permissions=True))

		self.assertEqual(
			frappe.db.get_value("User", user.name, "default_workspace"),
			DINEXT_WORKSPACE,
		)

	def test_existing_user_default_workspace_untouched_by_configure(self):
		email = f"ws-keep-{random_string(8).lower()}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Keep",
				"last_name": "Workspace",
				"send_welcome_email": 0,
				"user_type": "System User",
			}
		)
		# after_insert still runs and may set default_workspace; clear it afterwards
		user.flags.ignore_permissions = True
		user.insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("User", user.name, force=True, ignore_permissions=True))

		# Simulate a pre-existing empty preference that configure must not touch
		frappe.db.set_value("User", user.name, "default_workspace", "", update_modified=False)
		configure_workspace_menu()
		self.assertFalse(frappe.db.get_value("User", user.name, "default_workspace"))

	def test_user_after_insert_hook_is_registered(self):
		hooks = frappe.get_doc_hooks().get("User", {}).get("after_insert", [])
		self.assertIn(
			"dinext_common.setup.workspace.set_default_workspace_for_new_user",
			hooks,
		)

	def test_handler_skips_when_default_already_set(self):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"ws-preset-{random_string(8).lower()}@example.com",
				"first_name": "Preset",
				"default_workspace": "Build" if frappe.db.exists("Workspace", "Build") else DINEXT_WORKSPACE,
				"send_welcome_email": 0,
			}
		)
		# Call handler directly with a doc that already has default_workspace
		before = user.default_workspace
		set_default_workspace_for_new_user(user)
		self.assertEqual(user.default_workspace, before)

	def test_workspace_hubs_and_settings_roles(self):
		configure_workspace_menu()

		dinext = frappe.get_doc("Workspace", DINEXT_WORKSPACE)
		settings = frappe.get_doc("Workspace", SETTINGS_WORKSPACE)
		self.assertNotIn("Dinext Hub", [row.custom_block_name for row in dinext.custom_blocks])
		self.assertNotIn("Dinext Settings Hub", [row.custom_block_name for row in settings.custom_blocks])
		self.assertEqual({row.role for row in settings.roles}, set(SETTINGS_ROLES))
		self.assertEqual(settings.label, "Settings")
		self.assertEqual(settings.title, "Settings")

	def test_workspace_orientation_tours_cover_chrome_and_content(self):
		dinext = frappe.get_doc("Form Tour", "Dinext Workspace Orientation")
		self.assertTrue(dinext.is_standard)
		self.assertTrue(dinext.ui_tour)
		self.assertEqual(dinext.workspace_name, DINEXT_WORKSPACE)
		self.assertEqual(
			[step.element_selector for step in dinext.steps],
			[
				".page-title",
				".search-bar",
				".dropdown-help",
				".dropdown-navbar-user",
				'[data-dinext-tour="directions"]',
				'[data-dinext-tour="personal-lists"]',
				'[data-dinext-tour="help"]',
			],
		)
		chrome_positions = ("Bottom", "Bottom", "Bottom Right", "Bottom Right")
		for step, expected in zip(dinext.steps[:4], chrome_positions, strict=True):
			self.assertEqual(step.position, expected)
			self.assertTrue(step.ui_tour)
		for step in dinext.steps[4:]:
			self.assertEqual(step.position, "Top")
			self.assertTrue(step.ui_tour)
			self.assertNotIn(step.element_selector, (".desk-sidebar", ".layout-main-section"))
			self.assertNotIn(".desk-sidebar", step.element_selector)
			self.assertNotIn(".layout-main-section", step.element_selector)

		settings = frappe.get_doc("Form Tour", "Settings Workspace Orientation")
		self.assertTrue(settings.is_standard)
		self.assertTrue(settings.ui_tour)
		self.assertEqual(settings.workspace_name, SETTINGS_WORKSPACE)
		self.assertEqual(
			[step.element_selector for step in settings.steps],
			[
				".page-title",
				'[data-dinext-tour="section:workspaces"]',
				'[data-dinext-tour="section:configuration"]',
				'[data-dinext-tour="card:system-settings"]',
			],
		)
		self.assertEqual(settings.steps[0].position, "Bottom")
		for step in settings.steps:
			self.assertTrue(step.ui_tour)
			self.assertFalse(step.next_on_click)
		for step in settings.steps[1:]:
			self.assertEqual(step.position, "Top")

	def test_workspace_guidance_strings_have_russian_translations(self):
		with (
			Path(frappe.get_app_path("dinext_common")) / "translations" / "ru.csv"
		).open(encoding="utf-8", newline="") as handle:
			rows = {row[0]: row[1] for row in csv.reader(handle) if row}
		english_leftovers = re.compile(r"\b(Help|Desk|Settings)\b")
		for source in (
			"Documentation",
			"Guides and reference material for working with Dinext.",
			"Dinext Workspace Orientation",
			"Your Dinext workspace",
			"This workspace is your starting point. Use the left sidebar to move between Dinext workspaces.",
			"Search and commands",
			"Search for documents or type a command from the top bar.",
			"Desk Help menu",
			"Open Help for About, Keyboard shortcuts, and other Desk guides.",
			"Your profile menu",
			"Open your profile to change the account, language, and theme.",
			"Your workspace lists",
			"Needs Attention, Assigned to Me, and Liked show items that need your action.",
			"Dinext directions",
			"These cards open the Dinext areas available to you.",
			"Workspace documentation",
			"Open Documentation for guides and reference material.",
			"Settings Workspace Orientation",
			"Settings workspace",
			"This workspace is the starting point for system administration.",
			"Administrative workspaces",
			"Users, Tools, Integrations, Build, and Website open the administrative areas.",
			"System configuration",
			"These cards open site-wide records for language, naming, logs, and search.",
			"System Settings card",
			"Language, date formats, sessions, and system flags live here.",
		):
			self.assertIn(source, rows)
			self.assertTrue(rows[source].strip())
			self.assertIsNone(
				english_leftovers.search(rows[source]),
				f"Russian copy for {source!r} still contains English UI terms: {rows[source]!r}",
			)

	def test_onboarding_tours_omitted_when_disabled(self):
		from frappe.desk.doctype.form_tour.form_tour import get_onboarding_ui_tours

		original = frappe.db.get_single_value("System Settings", "enable_onboarding")
		frappe.db.set_single_value("System Settings", "enable_onboarding", 0)
		self.addCleanup(
			lambda: frappe.db.set_single_value("System Settings", "enable_onboarding", original)
		)
		frappe.clear_cache()
		self.assertEqual(get_onboarding_ui_tours(), [])

	def test_settings_configuration_catalog_omits_security_and_domain(self):
		omitted = {"Security Settings", "Domain Settings"}
		catalog_labels = {doctype for doctype, _description, _icon in SETTINGS_CONFIGURATION}
		self.assertFalse(omitted & catalog_labels)
		self.assertEqual(
			catalog_labels,
			{
				"System Settings",
				"Session Default Settings",
				"Document Naming Settings",
				"Log Settings",
				"Global Search Settings",
			},
		)
		seeded_targets = {
			(item["element_type"], item["target"]) for item in settings_cards()
		}
		self.assertNotIn(("DocType", "Security Settings"), seeded_targets)
		self.assertNotIn(("DocType", "Domain Settings"), seeded_targets)

	def test_hub_route_helpers(self):
		configure_workspace_menu()
		access = HubAccess()
		self.assertEqual(access.card_route("Workspace", DINEXT_WORKSPACE), "/app/dinext")
		self.assertEqual(access.card_route("DocType", "User"), "/app/user")
		if frappe.db.exists("Report", "Database Storage Usage By Tables"):
			self.assertEqual(
				access.card_route("Report", "Database Storage Usage By Tables"),
				"/app/query-report/Database%20Storage%20Usage%20By%20Tables",
			)
		if frappe.db.exists("Page", "permission-manager"):
			self.assertEqual(access.card_route("Page", "permission-manager"), "/app/permission-manager")
		self.assertEqual(access.card_route("URL", "https://example.com/path"), "https://example.com/path")
		self.assertEqual(access.card_route("URL", "/app/user"), "/app/user")
		self.assertIsNone(access.card_route("URL", "javascript:alert(1)"))
		self.assertIsNone(access.card_route("DocType", "Not Installed Dinext Target"))

	def test_dashboard_navigation_and_tour_hooks(self):
		app_path = Path(frappe.get_app_path("dinext_common"))
		self.assertFalse((app_path / "fixtures" / "custom_html_block.json").exists())
		js_path = app_path / "public" / "js" / "dashboard" / "navigation.js"
		css_path = app_path / "public" / "scss" / "_dashboard_navigation.scss"
		tour_js = (app_path / "public" / "js" / "dinext-tour.js").read_text()
		desk_js = (app_path / "public" / "js" / "dinext-desk.js").read_text()
		hooks_py = (app_path / "hooks.py").read_text()
		script = js_path.read_text() + (js_path.parent / "render.js").read_text()
		style = css_path.read_text()
		self.assertIn("/assets/dinext_common/css/dinext-tour.css", hooks_py)
		self.assertIn("/assets/dinext_common/js/dinext-tour.js", hooks_py)
		self.assertLess(
			hooks_py.index("/assets/dinext_common/js/dinext-tour.js"),
			hooks_py.index("/assets/dinext_common/js/dinext-desk.js"),
		)
		self.assertIn("patch_ui_tours", desk_js)
		self.assertIn("dinext_common.ui_tour", desk_js)
		self.assertIn("api.patch", desk_js)
		self.assertIn("onboarding_tours.bundle.js", desk_js)
		self.assertNotIn("personal-lists", desk_js)
		self.assertNotIn("Workspaces", desk_js)
		self.assertNotIn("Ваши списки", desk_js)
		self.assertNotIn("patch_onboarding_tour_translations", desk_js)
		self.assertIn("frappe.provide(\"dinext_common.ui_tour\")", tour_js)
		self.assertIn("place_anchor", tour_js)
		self.assertIn("sync_anchors", tour_js)
		self.assertIn("clear_anchors", tour_js)
		self.assertIn("dinext_common.ui_tour.raise", tour_js)
		self.assertIn("dinext_common.ui_tour.clear_raised", tour_js)
		self.assertIn("dinext_common.ui_tour.observe", tour_js)
		self.assertIn("has_tour_contract", tour_js)
		self.assertNotIn("DINEXT_TOUR_IDS", tour_js)
		self.assertNotIn("DINEXT_TOUR_SETTINGS", tour_js)
		self.assertIn("FormTour", tour_js)
		self.assertIn("OnboardingTour", tour_js)
		self.assertIn("__dinext_ui_tour_patched", tour_js)
		self.assertIn("__dinext_onboarding_wrapped", tour_js)
		self.assertIn("onDeselected", tour_js)
		self.assertIn("onReset", tour_js)
		self.assertIn("source.scrollIntoView", tour_js)
		self.assertNotIn("node.scrollIntoView", tour_js)
		self.assertIn("lock_scroll", tour_js)
		self.assertIn("unlock_scroll", tour_js)
		self.assertIn("prevent_scroll", tour_js)
		self.assertIn("preventDefault", tour_js)
		self.assertIn('style.overflow = "hidden"', tour_js)
		self.assertIn("keep_scroll_lock", tour_js)
		self.assertIn("resync_active_highlight", tour_js)
		self.assertIn("overlay.refresh", tour_js)
		self.assertLess(tour_js.index("const unlock_scroll"), tour_js.index("const clear_raised"))
		self.assertIn("clear_raised({ keep_scroll_lock: true })", tour_js)
		self.assertIn("onHighlightStarted", tour_js)
		self.assertIn("prepare_highlight", tour_js)
		self.assertIn("stageBackground", tour_js)
		self.assertIn('"#ffffff"', tour_js)
		prepare_js = tour_js[tour_js.index("const prepare_highlight") : tour_js.index("const raise")]
		self.assertIn("source.scrollIntoView", prepare_js)
		self.assertIn('block: "center"', prepare_js)
		self.assertIn("sync_anchors()", prepare_js)
		self.assertIn("set_lock_overflow(false)", prepare_js)
		self.assertIn("set_lock_overflow(true)", prepare_js)
		self.assertIn("el.isInView = () => true", prepare_js)
		self.assertIn("el.bringInView = () => {}", prepare_js)
		self.assertIn("pending_landmark", tour_js)
		self.assertIn("clear_raised({ keep_scroll_lock: pending_landmark })", tour_js)
		self.assertIn("pending_landmark = false", tour_js)
		highlight_js = tour_js[tour_js.index("const highlight_step") : tour_js.index("const patch_driver_hooks")]
		self.assertNotIn("source.scrollIntoView", highlight_js)
		self.assertNotIn("requestAnimationFrame", highlight_js)
		lock_js = tour_js[tour_js.index("const lock_scroll") : tour_js.index("const clear_raised")]
		self.assertIn("if (scroll_lock)", lock_js)
		self.assertLess(lock_js.index("if (scroll_lock)"), lock_js.index("overflow = \"hidden\""))
		self.assertLess(
			tour_js.index("stage.classList.add(STAGE_CUTOUT_CLASS)"),
			tour_js.index("overlay.parentElement.removeChild(overlay)"),
		)
		clear_raised_js = tour_js[tour_js.index("const clear_raised") : tour_js.index("const has_tour_contract")]
		self.assertLess(clear_raised_js.index("keep_scroll_lock"), clear_raised_js.index("clear_stage_cutout()"))
		self.assertNotIn("personal-lists", tour_js)
		self.assertNotIn("Workspaces", tour_js)
		self.assertNotIn("Ваши списки", tour_js)
		self.assertNotIn("DINEXT_TOUR_IDS", script)
		self.assertNotIn("DINEXT_TOUR_SETTINGS", script)
		self.assertNotIn("resolve_tour_sources", script)
		self.assertNotIn('!== "Dinext"', script)
		self.assertIn("kit.observe", script)
		self.assertIn("section:", script)
		self.assertIn("card:", script)
		self.assertIn("lists:", script)
		self.assertIn('"directions"', script)
		self.assertEqual(
			registry().pages[DINEXT_WORKSPACE]["landmarks"][DINEXT_DOCUMENTATION_CARD["target"]], "help",
		)
		self.assertIn('"personal-lists"', script)
		self.assertIn("frappe.set_route", script)
		self.assertIn("navigate_route", script)
		self.assertIn("/assets/frappe/icons/timeless/icons.svg", script)
		self.assertIn("frappe.new_doc", script)
		self.assertIn("make_create_bar", script)
		self.assertIn("make_column_heading", script)
		self.assertIn("make_type_badge", script)
		self.assertIn("make_page_row", script)
		self.assertIn("make_page_chip", script)
		self.assertIn("dinext-workspace-hub__page-chip", script)
		self.assertIn("dinext-workspace-hub__page-rows", script)
		self.assertIn("dinext-workspace-hub__create-buttons", script)
		self.assertIn("dinext-workspace-hub__create-btn", script)
		self.assertIn("dinext-workspace-hub__record", script)
		self.assertIn('make_icon("add"', script)
		self.assertIn("is_font_icon", script)
		self.assertIn("fa ", script)
		self.assertIn("aria-label", script)
		self.assertNotIn("make_create_column", script)
		self.assertNotIn("es-line-time", script)
		self.assertNotIn("es-line-alert-triangle", script)
		self.assertNotIn("__('Quick Create')", script)
		self.assertNotIn("__('No records')", script)
		self.assertNotIn("list-empty", script)
		self.assertNotIn("action.icon", script)
		self.assertNotIn("make_doctype_block", script)
		self.assertIn("frappe.route_history", script)
		self.assertIn("recent_routes", script)
		self.assertIn("allowed_workspaces", script)
		self.assertIn("title_field", script)
		self.assertIn("get_value", script)
		self.assertIn('classList.add("dinext-workspace-hub__page-chip-icon")', script)
		self.assertNotIn('__("{0} Workspace"', script)
		self.assertNotIn("Recently Opened", script)
		self.assertNotIn("recent_doctypes", script)
		self.assertNotIn("get_document_titles", script)
		self.assertNotIn("recent_from_route_history", script)
		self.assertNotIn("dropdown-toggle", script)
		self.assertNotIn("__('My Items')", script)
		self.assertNotIn("dinext-workspace-hub__personal-header", script)
		self.assertNotIn("label.className = 'dinext-workspace-hub__type-label'", script)
		self.assertNotIn("dinext-workspace-hub__chip", script)
		self.assertNotIn("dinext-workspace-hub__chip-label", script)
		self.assertIn("--dinext-hub-card-columns", script)
		self.assertIn(".dinext-workspace-hub__card-icon .icon", style)
		self.assertIn(
			".dinext-workspace-hub__card {\n\tdisplay: flex;\n\tgap: 0.75rem;\n\talign-items: flex-start;\n\tpadding: 1rem;\n\tborder: 1px solid var(--dark-border-color, var(--border-color));",
			style,
		)
		self.assertIn(".dinext-workspace-hub__card:focus-visible", style)
		self.assertIn(
			".dinext-workspace-hub__card:hover,\n.dinext-workspace-hub__card:focus-visible {\n\tborder-color: var(--border-primary, var(--btn-primary));\n\tbox-shadow: 0 0 0 1px var(--border-primary, var(--btn-primary));",
			style,
		)
		self.assertNotIn(
			".dinext-workspace-hub__card:hover {\n\tborder-color: var(--primary);",
			style,
		)
		self.assertIn(
			".dinext-workspace-hub__card:hover .dinext-workspace-hub__card-title",
			style,
		)
		self.assertIn("font-size: var(--text-tiny, 11px)", style)
		self.assertIn(".dinext-workspace-hub__lists", style)
		self.assertIn(".dinext-workspace-hub__pages", style)
		self.assertIn(".dinext-workspace-hub__page-rows", style)
		self.assertIn(".dinext-workspace-hub__page-chip:hover", style)
		self.assertIn("var(--border-radius-full, 999px)", style)
		self.assertIn("overflow: visible", style)
		self.assertIn("repeat(auto-fit, minmax(min(100%, 16rem), 1fr))", style)
		self.assertIn(".dinext-workspace-hub__list-items > li", style)
		self.assertIn(".dinext-workspace-hub__chip:hover", style)
		self.assertIn(".dinext-workspace-hub__create-btn:hover", style)
		self.assertIn(".dinext-workspace-hub__record", style)
		self.assertIn("gap: 0.12rem", style)
		self.assertIn("padding: 0.05rem 0", style)
		self.assertIn("var(--border-primary, var(--btn-primary))", style)
		self.assertIn("0 0 0 1px var(--border-primary, var(--btn-primary))", style)
		self.assertIn("var(--dark-border-color, var(--border-color))", style)
		self.assertIn("text-transform: none", style)
		self.assertIn(".dinext-workspace-hub__type-badge", style)
		self.assertIn(".dinext-workspace-hub__create-buttons", style)
		self.assertIn(".dinext-workspace-hub__type-icon .fa", style)
		self.assertIn(".dinext-workspace-hub__type-icon .octicon", style)
		self.assertIn("--dinext-hub-card-columns", style)
		self.assertIn("min(2, var(--dinext-hub-card-columns, 4))", style)
		self.assertNotIn("repeat(2, minmax(0, 1fr))", style)
		self.assertNotIn("repeat(auto-fit, minmax(220px, 1fr))", style)
		self.assertNotIn(".dinext-workspace-hub__doctypes", style)
		self.assertNotIn(".dinext-workspace-hub__create-menu", style)
		self.assertNotIn("repeat(5, minmax(0, 1fr))", style)
		self.assertNotIn(".dinext-workspace-hub__list-title-icon", style)
		self.assertNotIn("max-width: 5.5rem", style)
		self.assertNotIn(
			".dinext-workspace-hub__personal { margin-top: .75rem; border: 1px solid var(--border-color)",
			style,
		)

	def test_parse_attention_filter_and_invalid(self):
		parsed = parse_attention_filter(
			'[["Task","status","=","Overdue",false],["Task","type","!=","Issue",false]]',
			"Task",
		)
		self.assertEqual(parsed, [["status", "=", "Overdue"], ["type", "!=", "Issue"]])
		self.assertIsNone(parse_attention_filter("{not-json", "Task"))

	def test_assigned_list_includes_readable_todo(self):
		configure_workspace_menu()
		note = frappe.get_doc({"doctype": "Note", "title": f"hub-assign-{random_string(6)}", "public": 1})
		note.insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("Note", note.name, force=True, ignore_permissions=True))

		todo = frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": "hub assign",
				"allocated_to": "Administrator",
				"reference_type": "Note",
				"reference_name": note.name,
				"status": "Open",
			}
		)
		todo.insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("ToDo", todo.name, force=True, ignore_permissions=True))

		lists = build_section_personal_lists(
			"Test Lists", [{"document_type": "Note", "show_assigned": True}], limit=5
		)
		self.assertTrue(lists["show_assigned"])
		assigned = lists["assigned"]
		self.assertIn(note.name, {row["name"] for row in assigned})
		row = next(item for item in assigned if item["name"] == note.name)
		self.assertEqual(row["doctype"], "Note")
		self.assertIn("type_label", row)
		self.assertIn("icon", row)
		self.assertEqual(row["icon"], frappe.get_meta("Note").icon)
		self.assertIn("route", row)
		self.assertIn("modified", row)

	def test_section_assigned_merges_doctypes_and_applies_limit(self):
		configure_workspace_menu()
		notes = []
		for idx in range(3):
			note = frappe.get_doc(
				{"doctype": "Note", "title": f"hub-merge-{idx}-{random_string(4)}", "public": 1}
			)
			note.insert(ignore_permissions=True)
			notes.append(note)
			self.addCleanup(
				lambda name=note.name: frappe.delete_doc("Note", name, force=True, ignore_permissions=True)
			)
			todo = frappe.get_doc(
				{
					"doctype": "ToDo",
					"description": f"hub merge {idx}",
					"allocated_to": "Administrator",
					"reference_type": "Note",
					"reference_name": note.name,
					"status": "Open",
				}
			)
			todo.insert(ignore_permissions=True)
			self.addCleanup(
				lambda name=todo.name: frappe.delete_doc("ToDo", name, force=True, ignore_permissions=True)
			)

		# Second DocType contribution: ToDo itself (self-assigned open ToDos)
		extra_todos = []
		for idx in range(2):
			todo = frappe.get_doc(
				{
					"doctype": "ToDo",
					"description": f"hub-merge-todo-{idx}-{random_string(4)}",
					"allocated_to": "Administrator",
					"status": "Open",
				}
			)
			todo.insert(ignore_permissions=True)
			extra_todos.append(todo)
			self.addCleanup(
				lambda name=todo.name: frappe.delete_doc("ToDo", name, force=True, ignore_permissions=True)
			)
			link = frappe.get_doc(
				{
					"doctype": "ToDo",
					"description": f"link for {todo.name}",
					"allocated_to": "Administrator",
					"reference_type": "ToDo",
					"reference_name": todo.name,
					"status": "Open",
				}
			)
			link.insert(ignore_permissions=True)
			self.addCleanup(
				lambda name=link.name: frappe.delete_doc("ToDo", name, force=True, ignore_permissions=True)
			)

		lists = build_section_personal_lists("Merged Lists", [
			{"document_type": "Note", "show_assigned": True},
			{"document_type": "ToDo", "show_assigned": True, "show_quick_create": True},
		], limit=2)
		self.assertEqual(lists["list_limit"], 2)
		self.assertLessEqual(len(lists["assigned"]), 2)
		doctypes = {row["doctype"] for row in lists["assigned"]}
		self.assertTrue(doctypes.issubset({"Note", "ToDo"}))
		self.assertTrue(all("type_label" in row and "modified" in row for row in lists["assigned"]))
		create_doctypes = {row["doctype"] for row in lists["create_actions"]}
		if frappe.has_permission("ToDo", "create"):
			self.assertIn("ToDo", create_doctypes)
		self.assertNotIn("Note", create_doctypes)

	def _insert_public_note(self, title):
		note = frappe.get_doc({"doctype": "Note", "title": title, "public": 1})
		note.insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("Note", note.name, force=True, ignore_permissions=True))
		return note

	def _assign_note(self, note):
		todo = frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": f"hub assign {note.name}",
				"allocated_to": frappe.session.user,
				"reference_type": "Note",
				"reference_name": note.name,
				"status": "Open",
			}
		)
		todo.insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("ToDo", todo.name, force=True, ignore_permissions=True))
		return todo

	def test_parse_list_filter_and_invalid(self):
		parsed = parse_list_filter(
			'[["Note","public","=",1,false]]',
			"Note",
		)
		self.assertEqual(parsed, [["public", "=", 1]])
		self.assertEqual(parse_list_filter("", "Note"), [])
		self.assertIsNone(parse_list_filter("{not-json", "Note"))

	def test_assigned_and_liked_apply_list_filter(self):
		configure_workspace_menu()
		keep = self._insert_public_note(f"hub-keep-{random_string(6)}")
		drop = self._insert_public_note(f"hub-drop-{random_string(6)}")
		self._assign_note(keep)
		self._assign_note(drop)
		for note in (keep, drop):
			frappe.db.set_value("Note", note.name, "_liked_by", json.dumps([frappe.session.user]))

		match = [[["title", "like", f"%{keep.title}%"]]]
		lists = build_section_personal_lists("Filter Lists", [{
			"document_type": "Note", "show_assigned": True, "show_liked": True, "show_attention": True,
			"attention_filters": [[["public", "=", 1]]], "assigned_filters": match, "liked_filters": match,
		}], limit=5)
		assigned_names = {row["name"] for row in lists["assigned"]}
		liked_names = {row["name"] for row in lists["liked"]}
		attention_names = {row["name"] for row in lists["attention"]}
		self.assertIn(keep.name, assigned_names)
		self.assertNotIn(drop.name, assigned_names)
		self.assertIn(keep.name, liked_names)
		self.assertNotIn(drop.name, liked_names)
		self.assertIn(keep.name, attention_names)
		self.assertIn(drop.name, attention_names)

	def test_empty_list_filter_does_not_narrow_assigned(self):
		configure_workspace_menu()
		note = self._insert_public_note(f"hub-empty-filter-{random_string(6)}")
		self._assign_note(note)
		lists = build_section_personal_lists("Empty Filter", [{
			"document_type": "Note", "show_assigned": True, "assigned_filters": [[]],
		}], limit=5)
		self.assertIn(note.name, {row["name"] for row in lists["assigned"]})
