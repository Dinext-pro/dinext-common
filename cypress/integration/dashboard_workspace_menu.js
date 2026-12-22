const api = "dinext_common.dinext_dashboard.api.";

describe("Workspace menu in the dashboard editor", () => {
	const workspaceApi = "frappe.desk.doctype.workspace.workspace.";
	const sidebar = ".desk-sidebar";
	const section = (name) => `${sidebar} .standard-sidebar-section[data-title="${name}"]`;
	const entry = (title) => `${sidebar} .sidebar-item-container[item-name="${title}"]`;
	const controls = (title) => `${entry(title)} > .standard-sidebar-item .sidebar-item-control`;
	const toolbar = (name) => cy.get(`.dx-toolbar button[aria-label="${name}"]`);
	let fixture;

	before(() => {
		cy.task("dashboardSidebarSeed", null, { timeout: 180000 }).then((value) => {
			fixture = value;
		});
	});

	beforeEach(() => {
		// This suite uses Workspace permissions and has no calendar fixtures.
		cy.intercept({ pathname: "/api/method/frappe.desk.doctype.event.event.get_events" }, { body: { message: [] } });
	});

	after(() => {
		if (fixture) cy.task("dashboardSidebarCleanup", fixture.tag, { timeout: 180000 });
	});

	function open(user) {
		cy.login(user, user ? fixture.password : undefined);
		cy.openDesk(fixture.catalog_path);
		cy.get("#page-Workspaces .dx-dashboard-menu").should("exist");
	}

	function editDashboard(mode, mobile = false) {
		cy.get(".dinext-dashboard").should("not.have.attr", "aria-busy");
		const group = mobile ? ".menu-btn-group" : ".inner-group-button:has(.dx-dashboard-menu)";
		cy.get(`#page-Workspaces ${group} button`).should("be.visible").click({ scrollBehavior: false });
		cy.contains(`#page-Workspaces ${group} .dropdown-menu.show .dropdown-item`, mode)
			.click({ scrollBehavior: false });
		cy.get(".dx-toolbar strong").should("have.text", mode);
	}

	function hover([node]) {
		const frame = node.ownerDocument.defaultView.parent.document.querySelector("iframe.aut-iframe");
		const frameRect = frame.getBoundingClientRect();
		const scale = frameRect.width / frame.offsetWidth;
		const box = node.getBoundingClientRect();
		return Cypress.automation("remote:debugger:protocol", {
			command: "Input.dispatchMouseEvent",
			params: {
				type: "mouseMoved",
				x: frameRect.left + (box.left + box.width / 2) * scale,
				y: frameRect.top + (box.top + box.height / 2) * scale,
			},
		});
	}

	function dropBefore(title, nextTitle) {
		cy.get(entry(title)).then(([item]) => {
			const { ownerDocument } = item;
			const Sortable = ownerDocument.defaultView.Sortable;
			const next = ownerDocument.querySelector(entry(nextTitle));
			const from = item.parentElement;
			const to = next.parentElement;
			const source = Sortable.get(from);
			const destination = Sortable.get(to);
			expect(source, "source sortable").to.exist;
			expect(destination, "destination sortable").to.exist;
			expect(destination.option("group").name).to.eq(source.option("group").name);
			const oldIndex = [...from.children].indexOf(item);
			// Reproduce Sortable's DOM move and drop callback without relying on pointer timing.
			to.insertBefore(item, next);
			const newIndex = [...to.children].indexOf(item);
			source.option("onEnd")({ from, to, oldIndex, newIndex });
		});
	}

	it("opens both menu sections for a manager in either editor and closes on successful save", () => {
		open(fixture.other);
		for (const [mode, theme] of [["Customize for Me", "light"], ["Edit Shared Dashboard", "dark"]]) {
			editDashboard(mode);
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
			cy.get(section("Personal")).should("have.class", "show-control");
			cy.get(section("Public")).should("have.class", "show-control");
			cy.get(`${controls(fixture.catalog)} .setting-btn`).should("be.visible");
			cy.get("#page-Workspaces .editor-js-container").should("not.be.visible");
			cy.intercept({ method: "POST", url: `**/${api}save_layout`, times: 1 }, { statusCode: 409, body: {} }).as("rejectedSave");
			toolbar("Save").click();
			cy.wait("@rejectedSave").its("response.statusCode").should("eq", 409);
			cy.get(sidebar).should("have.class", "dx-editing-sidebar");
			toolbar("Save").should("be.enabled").click();
			cy.get(".dx-toolbar").should("not.exist");
			cy.get(`${sidebar} .show-control`).should("not.exist");
		}
	});

	it("persists a personal menu edit when Cancel discards the dashboard draft", () => {
		open(fixture.reader);
		editDashboard("Customize for Me");
		cy.get(section("Personal")).should("have.class", "show-control");
		cy.get(section("Public")).should("not.have.class", "show-control");
		cy.get(entry(fixture.manager_pages[0])).should("not.exist");
		const [parent, child] = fixture.owner_pages;
		cy.get(`${entry(child)} > .standard-sidebar-item`).scrollIntoView().then(hover);
		cy.get(`${controls(child)} .setting-btn`).click({ scrollBehavior: false });
		cy.get(`${controls(child)} .dropdown-item[title="Edit Workspace"]`).click({ scrollBehavior: false });
		cy.get(".modal.show [data-fieldname=parent] select").select(parent);
		cy.intercept("POST", `**/${workspaceApi}update_page`).as("updateEntry");
		cy.contains(".modal.show button.btn-primary", "Update").click();
		cy.wait("@updateEntry").its("response.statusCode").should("eq", 200);
		cy.get(section("Personal")).should("have.class", "show-control");
		cy.get(section("Public")).should("not.have.class", "show-control");
		toolbar("Add Section").click();
		cy.get(".modal.show [data-fieldname=title] input").type("Unsaved sidebar test section");
		cy.contains(".modal.show button.btn-primary", "Add Section").click();
		cy.contains(".dinext-dashboard h3", "Unsaved sidebar test section").should("exist");
		toolbar("Cancel").click();
		cy.get(`${sidebar} .show-control`).should("not.exist");
		cy.reload();
		cy.get(`${entry(parent)} > .sidebar-child-item`).find(`[item-name="${child}"]`).should("exist");
		cy.contains(".dinext-dashboard h3", "Unsaved sidebar test section").should("not.exist");
	});

	it("keeps the menu in view mode for a user with no editable entries", () => {
		open(fixture.viewer);
		editDashboard("Customize for Me");
		toolbar("Add Section").should("be.visible");
		cy.get(sidebar).should("not.have.class", "show-hidden-workspaces");
		cy.get(`${sidebar} .show-control`).should("not.exist");
		toolbar("Cancel").click();
	});

	it("persists the order and nesting of personal and public entries in separate requests", () => {
		open(fixture.other);
		editDashboard("Edit Shared Dashboard");
		cy.get(section("Personal")).should("have.class", "show-control");
		const [parent, movable, child] = fixture.manager_pages;
		const [first, second] = fixture.public;
		cy.intercept("POST", `**/${workspaceApi}sort_pages`, (request) => {
			const params = new URLSearchParams(request.body);
			const personal = JSON.parse(params.get("sb_private_items"));
			const publicItems = JSON.parse(params.get("sb_public_items"));
			if (personal.length) {
				expect(publicItems).to.be.empty;
				expect(personal.find(({ title }) => title === movable).parent_page).to.eq(parent);
				request.alias = "sortPersonal";
			} else {
				const rows = publicItems.filter(({ title }) => fixture.public.includes(title));
				expect(rows.map(({ title }) => title)).to.deep.eq([second, first]);
				// Commit only the two synthetic pages on the shared local site.
				params.set("sb_public_items", JSON.stringify(rows));
				request.body = params.toString();
				request.alias = "sortPublic";
			}
		});
		cy.get(`${controls(parent)} .drop-icon`).click();
		dropBefore(movable, child);
		cy.wait("@sortPersonal", { requestTimeout: 15000 }).its("response.body.message").should("eq", true);
		dropBefore(second, first);
		cy.wait("@sortPublic", { requestTimeout: 15000 }).its("response.body.message").should("eq", true);
		cy.reload();
		cy.get(`${entry(parent)} > .sidebar-child-item`).find(`[item-name="${movable}"]`).should("exist");
		cy.get(`${section("Public")} > .sidebar-item-container`).should(($items) => {
			const titles = [...$items].map((item) => item.getAttribute("item-name"));
			expect(titles.indexOf(second)).to.be.lessThan(titles.indexOf(first));
		});
	});

	it("restores the standard menu on navigation from the desktop flyout and mobile sidebar", () => {
		open();
		editDashboard("Edit Shared Dashboard");
		cy.get("#page-Workspaces .sidebar-toggle-btn:visible").click();
		cy.get("body").should("have.class", "dinext-ws-sidebar-collapsed");
		cy.get("#page-Workspaces .dinext-ws-rail-section").then(hover);
		cy.get("body").should("have.class", "dinext-ws-sidebar-hover-open");
		cy.get(`${controls(fixture.catalog)} .setting-btn`).should("be.visible");
		cy.window().then((win) => win.frappe.set_route("List", "Workspace", "List"));
		cy.window().should((win) => expect(win.frappe.get_route().slice(0, 2)).to.deep.eq(["List", "Workspace"]));
		cy.get(sidebar).should("not.have.class", "dx-editing-sidebar");
		cy.get(`${sidebar} .show-control`).should("not.exist");

		cy.viewport(390, 844);
		cy.openDesk(fixture.catalog_path);
		editDashboard("Edit Shared Dashboard", true);
		toolbar("Cancel").should("be.visible");
		cy.scrollTo("top", { ensureScrollable: false });
		cy.get("#page-Workspaces .page-head .sidebar-toggle-btn:visible").click({ scrollBehavior: false });
		cy.get(`.overlay-sidebar.opened ${controls(fixture.public[0])} .setting-btn`).scrollIntoView().should("be.visible");
		cy.window().then((win) => win.frappe.set_route(fixture.native_path.slice("/app/".length)));
		cy.location("pathname").should("eq", fixture.native_path);
		cy.get(`${sidebar} .show-control`).should("not.exist");
		cy.get(".overlay-sidebar.opened").should("not.exist");
		cy.viewport(1440, 900);
		cy.window().its("frappe.workspace.editor.isReady").then((ready) => ready);
		cy.get("#page-Workspaces .btn-edit-workspace").click();
		cy.get("#page-Workspaces .layout-main-section").should("have.class", "edit-mode");
		cy.get(section("Public")).should("have.class", "show-control");
		cy.contains("#page-Workspaces button", "Discard").click();
	});

	it("renders with the cached Workspace bridge while fresh Desk loads the versioned bridge", () => {
		open(fixture.reader);
		cy.get('script[src*="/assets/dinext_common/js/dashboard_workspace.js?v="]').should("exist");
		cy.contains(".dinext-dashboard .dinext-workspace-hub__card", "External help").should("exist");
		cy.window().then((win) => {
			const workspace = win.frappe.workspace;
			const host = win.document.createElement("div");
			host.dataset.cachedBridge = "";
			workspace.body[0].append(host);
			const legacy = new win.dinext_common.dashboard.Dashboard(workspace, host, () => {});
			return cy.contains("[data-cached-bridge] .dinext-workspace-hub__card", "External help")
				.should("exist")
				.then(() => legacy.destroy());
		});
	});
});
