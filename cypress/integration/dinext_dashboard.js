const api = "dinext_common.dinext_dashboard.api.";
const title = "Dashboard UI " + Date.now();
const name = title + "-Administrator";
const sharedTitle = title + " Shared";
const settingsTitle = title + " Settings";
const transferTitle = title + " Transfer";
const importedTitle = transferTitle + " Copy";
const sectionTitle = title + " Sections";
const layoutTypesTitle = title + " Layout Types";
const sourceTitle = title + " Sources";
const recordsTitle = title + " Records";
const recordName = recordsTitle + " & Counts";
const widgetMenuTitle = title + " Widget Menu";
const widgetMenuRecord = widgetMenuTitle + " Record";
const previewRecord = title + " Preview Card";
const appearanceTitle = title + " Widget Appearance";
const appearanceBlock = appearanceTitle + " HTML";
const heightTitle = title + " Content Height";
const heightBlock = heightTitle + " HTML";
const path = "/app/private/" + title.toLowerCase().replaceAll(" ", "-");
const menu = (label) => {
	cy.get("#page-Workspaces .dx-dashboard-menu:visible")
		.should("have.attr", "aria-label")
		.and("not.be.empty");
	cy.get("#page-Workspaces .dx-dashboard-menu:visible").click({ scrollBehavior: false });
	cy.contains("#page-Workspaces .dropdown-item:visible", label)
		.should(($item) => expect($item.find("svg use")).to.have.length(1))
		.click({ scrollBehavior: false });
};

function drag(handle, dx, dy) {
	const win = handle.ownerDocument.defaultView;
	const box = handle.getBoundingClientRect();
	for (const [type, t] of [
		["mousedown", 0],
		["mousemove", 0.1],
		["mousemove", 0.6],
		["mousemove", 1],
		["mouseup", 1],
	]) {
		handle.dispatchEvent(
			new win.MouseEvent(type, {
				clientX: box.left + box.width / 2 + dx * t,
				clientY: box.top + box.height / 2 + dy * t,
				buttons: type === "mouseup" ? 0 : 1,
				bubbles: true,
				cancelable: true,
				view: win,
			})
		);
	}
}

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

describe("Dinext Dashboard", { scrollBehavior: "center" }, () => {
	let orientationTask;
	beforeEach(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("be.visible");
	});

	after(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		if (orientationTask) {
			cy.call("frappe.client.delete", { doctype: "Task", name: orientationTask });
		}
		for (const page of [
			importedTitle,
			transferTitle,
			sectionTitle,
			layoutTypesTitle,
			sourceTitle,
			recordsTitle,
			widgetMenuTitle,
			appearanceTitle,
			heightTitle,
		]) {
			cy.call(
				"frappe.desk.doctype.workspace.workspace.delete_page",
				{
					page: JSON.stringify({ name: page, public: 1, title: page }),
				},
				{ failOnStatusCode: false }
			);
		}
		for (const name of [transferTitle, previewRecord]) {
			cy.call("frappe.client.delete", { doctype: "Number Card", name }, { failOnStatusCode: false });
		}
		for (const doctype of ["Number Card", "Dashboard Chart"]) {
			for (const name of [recordName, widgetMenuRecord]) {
				cy.call("frappe.client.delete", { doctype, name }, { failOnStatusCode: false });
			}
		}
		for (const name of [appearanceBlock, heightBlock]) {
			cy.call("frappe.client.delete", { doctype: "Custom HTML Block", name }, { failOnStatusCode: false });
		}
		cy.call("frappe.desk.doctype.workspace.workspace.delete_page", {
			page: JSON.stringify({ name, public: 0, title }),
		});
		cy.call("frappe.desk.doctype.workspace.workspace.delete_page", {
			page: JSON.stringify({ name: sharedTitle, public: 1, title: sharedTitle }),
		});
		cy.call("frappe.desk.doctype.workspace.workspace.delete_page", {
			page: JSON.stringify({ name: settingsTitle, public: 1, title: settingsTitle }),
		});
	});

	it("creates and saves sections directly in the shared and personal editors", () => {
		cy.call(api + "create_dashboard", { title: sectionTitle, public: 1 });
		cy.openDesk("/app/" + sectionTitle.toLowerCase().replaceAll(" ", "-"));
		for (const [mode, label, theme] of [
			["Edit Shared Dashboard", "Shared section", "light"],
			["Customize for Me", "Personal section", "dark"],
		]) {
			menu(mode);
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
			const addSection = '.dx-toolbar button[aria-label="Add Section"]';
			cy.get(addSection).prev().should("have.attr", "aria-label", "Add Widget");
			cy.get(addSection).click();
			cy.window().its("frappe.ui.open_dialogs").should("have.length", 1);
			cy.get(".dx-catalog").should("not.exist");
			cy.get(".modal.show").within(() => {
				cy.get("[data-fieldname=title] input").type(label);
				cy.get("[data-fieldname=columns] input").clear().type("3");
				cy.get("input[data-fieldname=auto_height]").should("be.checked");
				cy.get("[data-fieldname=h] input").should("not.be.visible");
				cy.contains("button.btn-primary", "Add Section").click();
			});
			cy.get(".modal.show").should("not.exist");
			cy.contains(".dinext-dashboard section", label)
				.closest(".grid-stack-item")
				.find('.dx-controls button[aria-label="Add Widget"]')
				.should("be.visible");
			cy.contains(".dx-toolbar button", "Save").click();
			cy.get(".dx-toolbar").should("not.exist");
			cy.reload();
			cy.contains(".dinext-dashboard h3", label).should("be.visible");
		}
	});

	it("fits dynamic content and uses the same grid for viewing and editing", () => {
		cy.viewport(1440, 900);
		cy.call("frappe.client.insert", {
			doc: {
				doctype: "Custom HTML Block",
				__newname: heightBlock,
				html: '<div data-height-content style="height:36px">Dynamic content</div>',
			},
		});
		cy.call(api + "create_dashboard", { title: heightTitle, public: 1 });
		const getLayout = (shared = 1) => cy.call(api + "get_dashboard", { workspace: heightTitle, shared }).its("body.message");
		getLayout().then(({ revision }) => cy.call(api + "save_layout", {
			workspace: heightTitle, shared: 1, revision,
			patch: {
				"user-fit-section": { kind: "section", title: "Dynamic section", x: 8, y: 2, w: 4, columns: 1, h: 6, auto_height: true },
				"user-fit-content": { kind: "custom_block", target: heightBlock, parent: "user-fit-section", x: 0, y: 0, w: 1, h: 5, auto_height: true },
				"user-next": { kind: "header", title: "Next widget", x: 8, y: 9, w: 4, h: 3 },
				"user-default-height": { kind: "section", title: "Fixed section", x: 0, y: 13, w: 3, auto_height: false },
				"user-fixed-child": { kind: "header", title: "Fixed section content", parent: "user-default-height", h: 2 },
				"user-short": {
					kind: "navigation", title: "Short link", target_type: "URL", target: "https://example.test",
					density: "compact", x: 0, y: 2, w: 3, h: 2,
				},
			},
		}));
		cy.openDesk("/app/" + heightTitle.toLowerCase().replaceAll(" ", "-"));
		const tile = (id) => `.dinext-dashboard .grid-stack-item[gs-id="user-${id}"]`;
		const scrollport = (id) => `${tile(id)} > .grid-stack-item-content`;
		const content = () => cy.get(`${tile("fit-content")} .widget-body > *`).shadow().find("[data-height-content]");
		const resize = (height) => content().then(([$content]) => {
			$content.ownerDocument.defaultView.requestAnimationFrame(() => ($content.style.height = `${height}px`));
		});
		const position = ($tile) => {
			const { x, y, w, h } = $tile[0].gridstackNode;
			return { x, y, w, h };
		};
		const fits = (id) => cy.get(scrollport(id)).should(([$el]) => {
			expect($el.scrollHeight, `${id} fits its scrollport`).to.be.at.most($el.clientHeight + 1);
		});
		const activeTheme = (theme) => {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
		};
		const waitForFit = () => {
			cy.get(`${tile("fit-content")} .dx-content.dx-loaded`).should("exist");
			cy.window().then(async (win) => {
				await win.document.fonts.ready;
				await new Cypress.Promise((resolve) => win.requestAnimationFrame(() => win.requestAnimationFrame(resolve)));
			});
			cy.window().should(({ frappe }) => {
				const view = frappe.workspace.dashboard.view;
				expect(view.pendingHeights.size).to.eq(0);
				expect(view.heightFrame ?? null).to.eq(null);
			});
		};
		let baseline;
		activeTheme("light");
		content().should("be.visible");
		waitForFit();
		fits("fit-content");
		cy.get(tile("fit-section")).should(($tile) => {
			expect(position($tile)).to.include({ x: 8, y: 2, w: 4 });
			expect(position($tile).h).to.be.lessThan(6);
		}).then(($tile) => { baseline = position($tile); });
		cy.get(tile("next")).should(($tile) => expect(position($tile).y).to.eq(9));
		cy.get(tile("default-height")).should(($tile) => expect(position($tile).h).to.eq(8));
		fits("short");
		menu("Customize for Me");
		cy.get(`${tile("fit-section")} > .dx-controls [aria-label="Edit"]`).should("be.visible");
		waitForFit();
		cy.get(tile("fit-section")).should(($tile) => expect(position($tile)).to.deep.eq(baseline));
		cy.get(tile("next")).should(($tile) => expect(position($tile).y).to.eq(9));
		fits("short");
		cy.get(`${tile("fit-content")} > .dx-controls [aria-label="Edit"]`).click();
		cy.window().its("frappe.ui.open_dialogs").should("have.length", 1);
		cy.get(".modal.show input[data-fieldname=auto_height]").should("be.checked");
		cy.get(".modal.show .btn-modal-close").click();
		cy.get(".modal:visible").should("not.exist");
		activeTheme("dark");
		resize(390);
		fits("fit-content");
		fits("fit-section");
		cy.get(tile("next")).should(($tile) => expect(position($tile).y).to.be.greaterThan(9));
		resize(36);
		cy.get(tile("fit-section")).should(($tile) => expect(position($tile)).to.deep.eq(baseline));
		cy.get(tile("next")).should(($tile) => expect(position($tile).y).to.eq(9));
		getLayout(0).its("widgets").should((widgets) => {
			expect(widgets.find(({ id }) => id === "user-fit-section")).to.include({ x: 8, y: 2, h: 6, auto_height: true });
			expect(widgets.find(({ id }) => id === "user-next")).to.include({ x: 8, y: 9, h: 3 });
		});
		cy.get(`${tile("fit-section")} > .dx-controls [aria-label="Edit"]`).click();
		cy.window().its("frappe.ui.open_dialogs").should("have.length", 1);
		cy.get(".modal.show input[data-fieldname=auto_height]").should("be.checked").uncheck();
		cy.get(".modal.show [data-fieldname=h] input").should("be.visible").and("have.value", "6");
		cy.contains(".modal.show button.btn-primary", "Apply").click();
		cy.get(tile("fit-section")).should(($tile) => expect(position($tile).h).to.eq(6));
		resize(390);
		fits("fit-content");
		cy.get(scrollport("fit-section")).should(([$el]) => expect($el.scrollHeight).to.be.greaterThan($el.clientHeight));
		cy.get(tile("next")).should(($tile) => expect(position($tile).y).to.eq(9));
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
		getLayout(0).its("widgets").should((widgets) => {
			expect(widgets.find(({ id }) => id === "user-fit-section")).to.include({ h: 6, auto_height: false });
			expect(widgets.find(({ id }) => id === "user-fit-content")).to.include({ h: 5, auto_height: true });
		});
		cy.viewport(390, 844);
		activeTheme("light");
		resize(390);
		fits("fit-content");
		cy.get(scrollport("fit-section")).should(([$el]) => expect($el.scrollHeight).to.be.greaterThan($el.clientHeight));
	});

	it("omits layout types from the catalog and keeps an existing native spacer", () => {
		cy.call("frappe.desk.doctype.workspace.workspace.new_page", {
			new_page: JSON.stringify({
				title: layoutTypesTitle,
				label: layoutTypesTitle,
				public: 1,
				content: JSON.stringify([
					{ id: "heading", type: "header", data: { text: "Existing heading", col: 12 } },
					{ id: "space", type: "spacer", data: { col: 12 } },
				]),
			}),
		});
		cy.call(api + "set_enabled", { workspace: layoutTypesTitle, enabled: 1 });
		cy.openDesk("/app/" + layoutTypesTitle.toLowerCase().replaceAll(" ", "-"));
		cy.get('.dx-widget[data-kind="spacer"]').should("exist");
		menu("Customize for Me");
		cy.get(".dx-toolbar").should("be.visible");
		cy.get('.dx-widget[data-kind="spacer"]')
			.closest(".dx-body")
			.find('[aria-label="Save to Catalog"]')
			.should("not.exist");
		cy.contains(".dx-toolbar button", "Add Widget").click();
		const checkCatalog = () => {
			cy.get(".dx-catalog").should("not.have.attr", "aria-busy");
			cy.get(".modal.show [data-fieldname=kind] select").should(($select) => {
				const options = Array.from($select[0].options, (option) => option.value);
				expect(options).to.include("header");
				expect(options).not.to.include("section");
				expect(options).not.to.include("spacer");
			});
			cy.get('.dx-card[data-kind="section"], .dx-card[data-kind="spacer"]').should("not.exist");
		};
		checkCatalog();
		cy.get(".modal.show [data-fieldname=workspace] select").select(layoutTypesTitle);
		cy.contains('.dx-card[data-kind="header"]', "Existing heading").should("be.visible");
		checkCatalog();
	});

	it("keeps the native Roles picker usable in shared widget and preset dialogs", () => {
		menu("Edit Shared Dashboard");
		const roles = '.modal.show .multiselect-list[data-fieldname="roles"]';
		const role = "Workspace Manager";

		for (const [action, theme, width] of [
			["Edit", "light", 1440],
			["Save to Catalog", "dark", 320],
		]) {
			cy.viewport(width, 900);
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
			cy.contains(".dx-controls", "Documentation").find(`button[aria-label="${action}"]`).click();
			cy.window().its("frappe.ui.open_dialogs").should("have.length", 1);
			cy.get(roles).should(($picker) => {
				const picker = $picker[0];
				const fieldWidth = picker.closest(".frappe-control").clientWidth;
				expect(picker.getBoundingClientRect().width, "Roles field width").to.be.closeTo(fieldWidth, 2);
				expect(fieldWidth).to.be.greaterThan(100);
			});
			cy.get(`${roles} > [data-toggle="dropdown"]`).click();
			cy.get(`${roles} > .dropdown-menu.show`).should(($menu) => {
				const dropdown = $menu[0];
				const bounds = dropdown.getBoundingClientRect();
				expect(bounds.width).to.be.closeTo(dropdown.parentElement.clientWidth, 2);
				expect(bounds.left).to.be.at.least(0);
				expect(bounds.right).to.be.at.most(dropdown.ownerDocument.defaultView.innerWidth);
			});
			cy.get(`${roles} .dropdown-menu.show input`).type(role);
			cy.contains(`${roles} .selectable-item`, role).click();
			cy.get(`${roles} .status-text`).should("have.text", role);
			cy.window().its("cur_dialog").should((dialog) => {
				expect(dialog.get_value("roles")).to.deep.equal([role]);
			});
			cy.get(`${roles} .clear-selections`).click();
			cy.window().its("cur_dialog").should((dialog) => {
				expect(dialog.get_value("roles")).to.deep.equal([]);
			});
			cy.get(".modal.show .btn-modal-close").click();
			cy.get(".modal.show").should("not.exist");
		}

		cy.contains(".dx-toolbar button", "Cancel").click();
	});

	it("edits visibility and independent DocType filters on the shared page", () => {
		menu("Edit Shared Dashboard");
		const edit = (title) =>
			cy.contains(".dx-controls", title).find('button[title="Edit"]').click();
		edit("Documentation");
		cy.get(".modal.show [data-fieldname=roles]").should("be.visible");
		cy.get(".modal.show [data-fieldname=disabled] input:enabled:visible").check();
		cy.contains(".modal.show button", "Apply").click();
		cy.contains(".dx-controls", "Disabled · Documentation").should("exist");
		edit("Disabled · Documentation");
		cy.get(".modal.show [data-fieldname=disabled] input:enabled:visible").should("be.checked").uncheck();
		cy.contains(".modal.show button", "Apply").click();
		cy.contains(".dx-controls", "Disabled · Documentation").should("not.exist");
		cy.contains(".dx-toolbar button", "Add Widget").click();
		cy.get(".modal.show [data-fieldname=kind] select").select("assigned");
		cy.contains(".dx-card[data-kind=assigned]", "Create New").contains("Configure").click();
		const area = ".modal.show [data-fieldname=sources_area]";
		cy.get(area).should("be.visible");
		cy.get(area + ' button[aria-label="Add DocType"]').click();
		cy.get(area + " input[data-fieldname=document_type]:enabled:visible").should("have.length", 2)
			.each((input, idx) => cy.wrap(input).type(idx ? "ToDo" : "Note").blur());
		cy.get(area + " .filter-area").should("have.length", 2);
		cy.get(area + " .add-filter").first().click();
		cy.get(area + " .filter-area").last().find(".empty-filters").should("be.visible");
		cy.get(area + ' button[title="Remove"]').last().click();
		cy.get(area + " .filter-area").should("have.length", 1);
		cy.get(".modal.show .btn-modal-close").last().click();
		cy.get(".modal.show .btn-modal-close").last().click();
		cy.contains(".dx-toolbar button", "Cancel").click();
	});

	it("shows the inherited source and discards an abandoned source change", () => {
		const workspace = sourceTitle;
		const route = "/app/" + workspace.toLowerCase().replaceAll(" ", "-");
		const shortcut = "Open tasks";
		const originalFilter = JSON.stringify([["ToDo", "status", "=", "Open"]]);
		cy.call("frappe.client.insert", {
			doc: {
				doctype: "Workspace",
				title: workspace,
				label: workspace,
				public: 1,
				content: JSON.stringify([
					{ id: "tasks", type: "shortcut", data: { shortcut_name: shortcut, col: 4 } },
				]),
				shortcuts: [
					{
						label: shortcut,
						type: "DocType",
						link_to: "ToDo",
						doc_view: "List",
						stats_filter: originalFilter,
					},
				],
			},
		});
		cy.call(api + "set_enabled", { workspace, enabled: 1 });
		cy.openDesk(route);
		cy.window().then((win) => win.frappe.ui.set_theme("light"));
		cy.get("html").should("have.attr", "data-theme", "light");
		menu("Customize for Me");
		const editShortcut = () => {
			cy.contains(".shortcut-widget-box .dx-widget-heading-line .dx-controls", shortcut)
				.find('[aria-label="Edit"]').click();
			cy.location("pathname").should("eq", route);
			cy.window().its("cur_dialog").should((dialog) => {
				expect(dialog.display).to.eq(true);
				expect(dialog.get_value("title")).to.eq(shortcut);
			});
		};
		editShortcut();
		const appearance = { accent: "green", background: "blue", border: "line", density: "compact", align: "center" };
		const appearanceField = (field) => cy.get(`.modal.show [data-fieldname=${field}] select`);
		for (const field of Object.keys(appearance)) {
			appearanceField(field).then(($select) => {
				const options = Array.from($select[0].options);
				expect(options[0].value, field).to.eq("");
				expect(options.map((option) => option.label)).not.to.include("[object Object]");
			});
		}
		const source = ".modal.show .dx-source-settings";
		const replacement = ".modal.show [data-fieldname=change_source] input:enabled:visible";
		const target = ".modal.show [data-fieldname=target] input:visible";
		cy.get(source)
			.should("be.visible")
			.and("contain", "Current Source")
			.and("contain", "ToDo")
			.and("contain", "List");
		cy.get(source)
			.should("contain", "Status = Open")
			.find("input, textarea, select")
			.should("not.exist");
		cy.get(target).should("not.exist");
		cy.get(replacement).check();
		cy.get(target).should("be.visible");
		cy.window().then((win) => win.cur_dialog.set_value("target", "User"));
		cy.window().its("fltr.doctype").should("eq", "User");
		cy.window().then((win) => win.fltr.add_filter("User", "enabled", "=", 1));
		cy.window().its("fltr").should((group) => {
			const [filter] = group.get_filters();
			expect(filter.slice(0, 3)).to.deep.equal(["User", "enabled", "="]);
			expect(Number(filter[3])).to.eq(1);
		});
		cy.get(source).should("contain", "Status = Open");
		cy.window().then((win) => win.cur_dialog.set_value("change_source", 0));
		cy.get(replacement).should("not.be.checked");
		cy.get(target).should("not.exist");
		for (const [field, choice] of Object.entries(appearance)) appearanceField(field).select(choice);
		cy.contains(".modal.show button.btn-primary", "Apply").click();
		cy.get(".modal.show").should("not.exist");
		cy.contains(".dx-toolbar button", "Save").should("be.visible").click({ scrollBehavior: false });
		cy.get(".dx-toolbar").should("not.exist");
		cy.call(api + "get_dashboard", { workspace, include_source_settings: 1 })
			.its("body.message.widgets.0")
			.should((row) => {
				expect(row).to.include(appearance);
				expect(row.data.stats_filter).to.eq(originalFilter);
				expect(row.settings).not.to.have.any.keys(
					"target",
					"target_type",
					"filters",
					"view",
					"source_settings"
				);
			});

		menu("Customize for Me");
		editShortcut();
		for (const field of Object.keys(appearance)) appearanceField(field).select(0).should("have.value", "");
		cy.contains(".modal.show button.btn-primary", "Apply").click();
		cy.get(".modal.show").should("not.exist");
		cy.contains(".dx-toolbar button", "Save").should("be.visible").click({ scrollBehavior: false });
		cy.get(".dx-toolbar").should("not.exist");
		cy.call(api + "get_dashboard", { workspace }).its("body.message.widgets.0").should((row) => {
			for (const field of Object.keys(appearance)) expect(row[field] || "", field).to.eq("");
			expect(row.data.stats_filter).to.eq(originalFilter);
		});

		menu("Customize for Me");
		editShortcut();
		cy.get(source).should("contain", "Status = Open");
		cy.get(replacement).check();
		cy.get(target).should("be.visible");
		cy.window().then((win) => win.cur_dialog.set_value("target", "User"));
		cy.window().its("fltr.doctype").should("eq", "User");
		cy.contains(".modal.show button.btn-primary", "Apply").click();
		cy.get(".modal.show").should("not.exist");
		editShortcut();
		cy.get(source).should("contain", "User").and("contain", "No filters");
		cy.get(replacement).should("not.exist");
		cy.get(".modal.show .btn-modal-close").click();
		cy.get(".modal:visible").should("not.exist");
		cy.contains(".dx-toolbar button", "Cancel").click({ scrollBehavior: false });
		cy.get(".dx-toolbar").should("not.exist");
	});

	it("keeps a widget heading visible and adapts its surface to the active theme", () => {
		const workspace = appearanceTitle;
		const heading = "A long link card title with the full text available from its label";
		const widget = '.dinext-dashboard [data-widget-id="user-scrolling-links"]';
		const html = '.dinext-dashboard [data-widget-id="user-appearance-html"]';
		cy.call("frappe.client.insert", {
			doc: {
				doctype: "Custom HTML Block",
				__newname: appearanceBlock,
				html: "<p>Synthetic HTML block</p>",
			},
		});
		cy.call(api + "create_dashboard", { title: workspace, public: 1 });
		cy.call(api + "get_dashboard", { workspace, shared: 1 }).its("body.message.revision").then((revision) =>
			cy.call(api + "save_layout", {
				workspace, shared: 1, revision,
				patch: {
					"user-section": { kind: "section", title: "Independent section", columns: 12, h: 9 },
					"user-appearance-html": {
						kind: "custom_block", target: appearanceBlock, parent: "user-section", x: 4, y: 7, w: 6, h: 4,
					},
					"user-scrolling-links": {
						kind: "card", title: heading, icon: "organization", w: 4, h: 5,
						parent: "user-section",
						background: "green", accent: "yellow", border: "accent",
						links: Array.from({ length: 12 }, (_, index) => `DocType|ToDo|Link ${index + 1}`).join("\n"),
					},
				},
			})
		);
		cy.openDesk("/app/" + workspace.toLowerCase().replaceAll(" ", "-"));
		cy.get(`${widget} .link-item`).should("have.length", 12);
		cy.get(`${html} .widget-body > *`).shadow().find("p").should("have.text", "Synthetic HTML block");
		cy.get(`${html} .dx-widget-heading`).should("not.exist");
		let lightSurface;
		for (const theme of ["light", "dark"]) {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
			cy.get(widget).then(([$widget]) => {
				const head = $widget.querySelector(".widget-head.dx-widget-heading");
				expect(head, "the native widget header").not.to.be.null;
				const label = head.querySelector(".widget-title");
				const icon = head.querySelector(".dx-widget-heading-icon");
				const scrollport = $widget.closest(".grid-stack-item-content");
				const section = $widget.closest('[data-widget-id="user-section"]');
				const sectionScrollport = section.closest(".grid-stack-item-content");
				const sectionY = section.getBoundingClientRect().top;
				const link = $widget.querySelector(".link-item");
				const center = (rect) => (rect.top + rect.bottom) / 2;
				const text = label.querySelector(".ellipsis");
				expect(label.textContent).to.eq(heading);
				expect(label.title).to.eq(heading);
				expect(text.scrollWidth).to.be.greaterThan(text.clientWidth);
				expect(center(icon.getBoundingClientRect())).to.be.closeTo(center(label.getBoundingClientRect()), 1);
				scrollport.scrollTop = 65;
				const y = head.getBoundingClientRect().top;
				const linkY = link.getBoundingClientRect().top;
				scrollport.scrollTop = 120;
				expect(head.getBoundingClientRect().top).to.be.closeTo(y, 1);
				expect(link.getBoundingClientRect().top).to.be.closeTo(linkY - 55, 1);
				expect(sectionScrollport.scrollTop).to.eq(0);
				expect(section.getBoundingClientRect().top).to.be.closeTo(sectionY, 1);
				const win = $widget.ownerDocument.defaultView;
				const surface = win.getComputedStyle($widget).backgroundColor;
				expect(win.getComputedStyle(head).backgroundColor).to.eq(surface);
				if (theme === "light") lightSurface = surface;
				else expect(surface).not.to.eq(lightSurface);
				const sectionHead = section.querySelector(":scope > .dx-widget-heading");
				sectionScrollport.scrollTop = Math.ceil(y - sectionHead.getBoundingClientRect().top);
				const sectionBounds = sectionHead.getBoundingClientRect();
				const childBounds = head.getBoundingClientRect();
				expect(childBounds.top).to.be.closeTo(sectionBounds.top, 2);
				const inBothHeadings = $widget.ownerDocument.elementFromPoint(
					childBounds.left + 10, sectionBounds.top + 6
				);
				expect(sectionHead.contains(inBothHeadings)).to.eq(true);
				sectionScrollport.scrollTop = 0;
			});
		}
		cy.viewport(390, 844);
		cy.get(`${widget} .widget-head`).should(($head) => {
			const head = $head[0];
			const { left, right } = head.getBoundingClientRect();
			const icon = head.querySelector(".dx-widget-heading-icon");
			expect(left).to.be.at.least(0);
			expect(right).to.be.at.most(391);
			expect(icon.getBoundingClientRect().height).to.be.greaterThan(0);
		});
	});

	it("keeps Desk and dashboard actions in the title row of configured cards and charts", () => {
		const workspace = recordsTitle;
		const route = "/app/" + workspace.toLowerCase().replaceAll(" ", "-");
		const docs = [
			{
				doctype: "Number Card",
				label: recordName,
				type: "Document Type",
				function: "Count",
			},
			{
				doctype: "Dashboard Chart",
				chart_name: recordName,
				chart_type: "Count",
				based_on: "creation",
				filters_json: "[]",
			},
		];
		for (const doc of docs) {
			cy.call("frappe.client.insert", {
				doc: { ...doc, document_type: "ToDo", is_public: 1, is_standard: 0 },
			});
		}
		cy.call(api + "create_dashboard", { title: workspace, public: 1 });
		cy.call(api + "get_dashboard", { workspace, shared: 1 })
			.its("body.message.revision")
			.then((revision) =>
				cy.call(api + "save_layout", {
					workspace,
					revision,
					shared: 1,
					patch: {
						"user-card": { kind: "number_card", target: recordName },
						"user-chart": { kind: "chart", target: recordName },
					},
				})
			);
		cy.openDesk(route);
		menu("Edit Shared Dashboard");
		cy.viewport(390, 900);
		cy.window().then((win) => win.frappe.ui.set_theme("dark"));
		cy.get("html").should("have.attr", "data-theme", "dark");
		for (const [id, slug, doctype, actions] of [
			["user-card", "number-card", "Number Card", "card-actions"],
			["user-chart", "dashboard-chart", "Dashboard Chart", "chart-actions"],
		]) {
			const head = `.grid-stack-item[gs-id="${id}"] .widget-head`;
			const nativeMenu = `${head} .${actions} > [data-toggle="dropdown"]`;
			cy.get(`${head} .dx-controls [aria-label="Duplicate"]`).should("be.visible");
			cy.get(nativeMenu).click();
			cy.get(`${head} .${actions} .dropdown-menu`).should("have.class", "show");
			cy.get(nativeMenu).click();
			cy.get(`${head} .dx-controls [aria-label="Edit"]`).should(([$edit]) => {
				const button = $edit.getBoundingClientRect();
				const label = $edit.closest(".dx-widget-heading-line").querySelector(".widget-title");
				const { top, bottom } = label.getBoundingClientRect();
				expect((button.top + button.bottom) / 2).to.be.closeTo((top + bottom) / 2, 1);
			}).click();
			const dialog = ".modal.show";
			const href = `/app/${slug}/${encodeURIComponent(recordName)}`;
			cy.window().its("frappe.ui.open_dialogs").should("have.length", 1);
			cy.get(`${dialog} [data-fieldname=change_source]`).should("not.exist");
			cy.contains(`${dialog} .dx-source-settings a`, recordName).should(($link) => {
				expect($link).to.have.attr("href", href);
				expect($link).to.have.attr("target", "_blank");
				expect($link).to.have.attr("rel", "noopener noreferrer");
			});
			cy.request(href).its("status").should("eq", 200);
			cy.call("frappe.desk.form.load.getdoc", { doctype, name: recordName })
				.its("body.docs.0.name")
				.should("eq", recordName);
			cy.location("pathname").should("eq", route);
			cy.get(`${dialog} .btn-modal-close`).click({ scrollBehavior: false });
			cy.get(".modal:visible").should("not.exist");
		}
		cy.contains(".dx-toolbar button", "Cancel").click();
	});

	it("runs native widget actions from the full menu row in both Workspace engines", () => {
		const route = "/app/" + widgetMenuTitle.toLowerCase().replaceAll(" ", "-");
		const record = widgetMenuRecord;
		const chartTitle = "A dashboard chart with a long label that remains available in its original form";
		for (const doc of [
			{
				doctype: "Number Card", label: record, type: "Document Type", function: "Count",
				background_color: "#e2f3e9", color: "#f2f2f2",
			},
			{
				doctype: "Dashboard Chart",
				chart_name: record,
				chart_type: "Count",
				based_on: "creation",
				filters_json: "[]",
			},
		]) {
			cy.call("frappe.client.insert", {
				doc: { ...doc, document_type: "ToDo", is_public: 1, is_standard: 0 },
			});
		}
		cy.call("frappe.client.insert", {
			doc: {
				doctype: "Workspace",
				title: widgetMenuTitle,
				label: widgetMenuTitle,
				public: 1,
				content: JSON.stringify([
					{ id: "count", type: "number_card", data: { number_card_name: record, col: 4 } },
					{ id: "chart", type: "chart", data: { chart_name: record, col: 8 } },
				]),
				number_cards: [{ label: record, number_card_name: record }],
				charts: [{ label: record, chart_name: record }],
			},
		});
		cy.openDesk(route);
		const action = (menu, id) => {
			cy.get(`${menu} > [data-toggle="dropdown"]`).click({ scrollBehavior: false });
			return cy.get(`${menu} .dropdown-menu.show a[data-action="${id}"]`);
		};
		const checkForm = (doctype, slug) => {
			cy.location("pathname", { timeout: 12000 }).should(
				"eq",
				`/app/${slug}/${encodeURIComponent(record)}`
			);
			cy.window().its("cur_frm.doc").should("include", { doctype, name: record });
			cy.go("back");
			cy.location("pathname").should("eq", route);
		};
		for (const [enabled, root] of [
			[false, ".editor-js-container"],
			[true, ".dinext-dashboard"],
		]) {
			if (enabled) {
				cy.call(api + "set_enabled", { workspace: widgetMenuTitle, enabled: 1 });
				cy.call(api + "get_dashboard", { workspace: widgetMenuTitle, shared: 1 })
					.its("body.message").then(({ revision, widgets }) => {
						const number = widgets.find((row) => row.kind === "number_card").id;
						const chart = widgets.find((row) => row.kind === "chart").id;
						cy.call(api + "save_layout", {
							workspace: widgetMenuTitle, shared: 1, revision,
							patch: { [number]: { icon: "organization" }, [chart]: { title: chartTitle, h: 3 } },
						});
					});
				cy.reload();
			}
			const card = `${root} .number-widget-box`;
			const cardMenu = `${card} .card-actions`;
			cy.get(`${card} .number`).should("be.visible");
			if (enabled) {
				let light;
				for (const theme of ["light", "dark"]) {
					cy.window().then((win) => win.frappe.ui.set_theme(theme));
					cy.get("html").should("have.attr", "data-theme", theme);
					cy.get(card).then(([box]) => {
						const win = box.ownerDocument.defaultView;
						const number = box.querySelector(".number");
						const fill = win.getComputedStyle(box).backgroundColor;
						expect(fill).not.to.eq(box.style.backgroundColor);
						expect(win.getComputedStyle(number).color).not.to.eq(number.style.color);
						if (theme === "light") light = fill;
						else expect(fill).not.to.eq(light);
					});
				}
			}
			action(cardMenu, "action-edit").parent().click("right", { scrollBehavior: false });
			checkForm("Number Card", "number-card");
			action(cardMenu, "action-edit").then(($link) => {
				const link = $link[0];
				const range = link.ownerDocument.createRange();
				range.selectNodeContents(link);
				const text = range.getBoundingClientRect();
				const bounds = link.getBoundingClientRect();
				cy.wrap(link).click(
					text.left - bounds.left + text.width / 2,
					text.top - bounds.top + text.height / 2,
					{ scrollBehavior: false }
				);
			});
			checkForm("Number Card", "number-card");
			cy.get(`${card} .number`).should("be.visible");
			const refresh = enabled ? "dinextCardRefresh" : "nativeCardRefresh";
			cy.intercept("POST", "**/api/method/frappe.desk.doctype.number_card.number_card.get_result").as(refresh);
			action(cardMenu, "action-refresh").parent().click("right", { scrollBehavior: false });
			cy.wait(`@${refresh}`).its("response.statusCode").should("eq", 200);
			if (enabled) cy.get(`${card} .widget-head .dx-widget-heading-icon`).should("be.visible");
			cy.location("pathname").should("eq", route);
			if (enabled) {
				cy.get(`${root} .dashboard-widget-box .widget-title > .ellipsis`)
					.should("have.text", chartTitle)
					.and("have.attr", "title", chartTitle);
			}
			const chartMenu = `${root} .dashboard-widget-box .chart-actions`;
			const editChart = action(chartMenu, "action-edit");
			if (enabled) {
				cy.get(`${chartMenu} .dropdown-menu.show .dropdown-item`).should(($items) => {
					for (const item of $items) {
						const { left, top, width, height } = item.getBoundingClientRect();
						const hit = item.ownerDocument.elementFromPoint(left + width / 2, top + height / 2);
						expect(item.contains(hit), item.textContent).to.eq(true);
					}
				});
			}
			editChart.click("right", {
				scrollBehavior: false,
			});
			checkForm("Dashboard Chart", "dashboard-chart");
		}
	});

	it("loads a Number Card preview in both themes at desktop and phone widths", () => {
		cy.call("frappe.client.insert", {
			doc: {
				doctype: "Number Card",
				label: previewRecord,
				type: "Document Type",
				function: "Count",
				document_type: "ToDo",
				is_public: 1,
				is_standard: 0,
			},
		});
		menu("Customize for Me");
		cy.contains(".dx-toolbar button", "Add Widget").click();
		cy.get(".modal.show [data-fieldname=search] input").type(previewRecord, { delay: 0 });
		cy.contains('.dx-card[data-kind="number_card"]', previewRecord)
			.find('[aria-label="Preview"]')
			.click({ scrollBehavior: false });
		const preview = '.modal.show [data-fieldname="preview"] [data-kind="number_card"]';
		for (const width of [1440, 390]) {
			cy.viewport(width, width === 390 ? 844 : 900);
			for (const theme of ["light", "dark"]) {
				cy.window().then((win) => win.frappe.ui.set_theme(theme));
				cy.get("html").should("have.attr", "data-theme", theme);
				cy.get(`${preview} .number`).should("be.visible");
				cy.get(`${preview} .dx-widget-heading`).should("contain.text", previewRecord);
			}
		}
		cy.get('.modal.show:has([data-fieldname="preview"]) .btn-modal-close')
			.click({ scrollBehavior: false });
		cy.get(".modal.show:has(.dx-catalog) .btn-modal-close").click({ scrollBehavior: false });
		cy.get(".modal:visible").should("not.exist");
	});

	it("keeps native pages opt-in and saves personal widgets without changing Workspace content", () => {
		const nativeActions = (visible) => {
			for (const action of ["edit", "new"]) {
				cy.get(`#page-Workspaces .workspace-footer .btn-${action}-workspace`).should(
					visible ? "be.visible" : "not.be.visible"
				);
			}
		};
		cy.call("frappe.desk.doctype.workspace.workspace.new_page", {
			new_page: JSON.stringify({
				title,
				label: name,
				public: 0,
				for_user: "Administrator",
				content: "[]",
			}),
		});
		cy.openDesk(path);
		cy.get(".editor-js-container").should("be.visible");
		cy.get(".dinext-dashboard").should("not.exist");
		nativeActions(true);
		menu("Enable Dashboard");
		cy.get(".dinext-dashboard").should("be.visible");
		nativeActions(false);
		cy.viewport(390, 900);
		const mobileMenu = '#page-Workspaces .menu-btn-group button[aria-label="Menu"]';
		cy.get(mobileMenu).click();
		cy.get("#page-Workspaces .menu-btn-group .dropdown-item:visible").should(($items) => {
			const dashboardItems = $items.toArray().filter((item) => item.textContent.trim().startsWith("Dashboard > "));
			expect(dashboardItems.length).to.be.greaterThan(0);
			for (const item of dashboardItems) expect(item.querySelector(".menu-item-icon svg use")).to.exist;
		});
		cy.get(mobileMenu).click();
		cy.viewport(1440, 900);
		menu("Customize for Me");
		cy.contains(".dx-toolbar button", "Add Widget").click();
		cy.get(".dx-catalog").should("be.visible");
		cy.get(".modal.show [data-fieldname=search] input").type("Heading");
		cy.contains(".dx-card", "Heading").contains("Configure").click();
		cy.get(".modal.show:has([data-fieldname=title])")
			.last()
			.within(() => {
				cy.get("[data-fieldname=title] input").type("Personal heading");
				cy.get("[data-fieldname=accent] select").select("green");
				cy.get(".btn-primary").click();
			});
		cy.contains(".dinext-dashboard h4", "Personal heading").should("be.visible");
		cy.get(".modal-backdrop, .dx-catalog").should("not.exist");
		cy.window().its("frappe.ui.open_dialogs").should("be.empty");
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
		cy.reload();
		cy.contains('.dx-widget[data-accent="green"] h4', "Personal heading").should("be.visible");
		menu("Customize for Me");
		cy.get('.dx-controls [aria-label="Duplicate"]').first().click();
		cy.get(".dinext-dashboard h4").should("have.length", 2);
		cy.get('.dx-controls [aria-label="Remove"]').first().click();
		cy.get(".dinext-dashboard h4").should("have.length", 1);
		cy.contains(".dx-toolbar button", "Cancel").click();
		cy.get(".dx-toolbar").should("not.exist");
		menu("Disable Dashboard");
		cy.get(".editor-js-container").should("be.visible");
		cy.get(".dinext-dashboard").should("not.exist");
		nativeActions(true);
		cy.call(api + "set_enabled", { workspace: name, enabled: 1 });
		cy.reload();
		cy.contains(".dinext-dashboard h4", "Personal heading").should("be.visible");
	});

	it("hides only widget tabs in dashboard settings and restores them for native Workspaces", () => {
		const widgets = ["number_cards", "charts", "shortcuts", "links", "quick_lists", "custom_blocks"];
		const checkTabs = (workspace, native) => {
			cy.window().should(({ cur_frm: frm }) => {
				expect(frm?.docname).to.eq(workspace);
				// Desk's hover menu can temporarily cover rendered form tabs.
				const tabIsShown = (field) => frm.fields_dict[field].tab.tab_link.is(":visible");
				expect(tabIsShown("title"), "Details tab").to.eq(true);
				expect(tabIsShown("roles"), "Roles tab").to.eq(true);
				for (const field of widgets) {
					expect(tabIsShown(field), field).to.eq(native);
				}
				expect(frm.get_active_tab().wrapper.is(":visible"), "active tab content").to.eq(true);
			});
			cy.contains(".page-head:visible button", "Dashboard Restrictions").should(
				native ? "not.exist" : "be.visible"
			);
		};
		const switchEditor = (enabled) => {
			cy.call(api + "set_enabled", { workspace: settingsTitle, enabled });
			cy.window().then((win) => win.cur_frm.reload_doc());
			checkTabs(settingsTitle, !enabled);
		};

		cy.call(api + "create_dashboard", { title: settingsTitle, public: 1 });
		menu("Workspace Settings");
		checkTabs("Dinext", false);
		cy.window().then((win) => win.frappe.set_route("Form", "Workspace", settingsTitle));
		checkTabs(settingsTitle, false);
		switchEditor(0);
		cy.window().then((win) => win.cur_frm.fields_dict.charts.tab.set_active());
		switchEditor(1);
		switchEditor(0);
		cy.window().then((win) => win.frappe.set_route("Form", "Workspace", "Dinext"));
		checkTabs("Dinext", false);
	});

	it("downloads selected dependencies and previews the JSON before importing a copy", () => {
		const workspace = transferTitle;
		const pathFor = (value) => "/app/" + value.toLowerCase().replaceAll(" ", "-");
		cy.call("frappe.client.insert", {
			doc: {
				doctype: "Number Card",
				label: workspace,
				type: "Document Type",
				document_type: "User",
				function: "Count",
				is_public: 1,
				is_standard: 0,
			},
		});
		cy.call(api + "create_dashboard", { title: workspace, public: 1 });
		cy.call(api + "get_dashboard", { workspace, shared: 1 })
			.its("body.message.revision")
			.then((revision) =>
				cy.call(api + "save_layout", {
					workspace,
					shared: 1,
					revision,
					patch: { "user-1": { kind: "number_card", target: workspace, accent: "blue" } },
				})
			);
		cy.openDesk(pathFor(workspace));
		cy.get('.dx-widget[data-kind="number_card"]').should("be.visible");
		let download;
		cy.window().then((win) => {
			cy.stub(win.URL, "createObjectURL").callsFake((blob) => {
				download = blob;
				return "blob:download";
			});
			cy.stub(win.HTMLAnchorElement.prototype, "click").as("download");
		});
		menu("Export Dashboard");
		cy.get(".modal.show .dx-transfer-row input").should("be.checked");
		cy.contains(".modal.show .btn-primary", "Download JSON").click();
		cy.get("@download").should("have.been.calledOnce");
		cy.get(".modal.show").should("not.exist");
		menu("Import Dashboard");
		cy.then(() => download.text()).then((raw) => {
			const packet = JSON.parse(raw);
			expect(packet.dependencies[0].definition.label).to.equal(workspace);
			cy.get(".modal.show input[type=file]").selectFile({
				contents: Cypress.Buffer.from(raw),
				fileName: "dashboard.json",
			});
		});
		cy.get(".modal.show [data-fieldname=new_title] input")
			.should("have.value", workspace)
			.type("{selectAll}" + importedTitle)
			.should("have.value", importedTitle);
		cy.contains(".modal.show .btn-primary", "Preview Import").click();
		cy.get(".modal.show h5").should("have.text", importedTitle);
		cy.contains(".modal.show .dx-transfer-row", workspace).should("contain", "Use existing");
		cy.contains(".modal.show .btn-primary", "Import Dashboard").click();
		cy.location("pathname").should("eq", pathFor(importedTitle));
		cy.get('.dx-widget[data-kind="number_card"][data-accent="blue"]').should("be.visible");
	});

	it("inherits shared edits, keeps personal fields and resets one widget", () => {
		const workspace = sharedTitle;
		const update = (shared, fields) =>
			cy
				.call(api + "get_dashboard", { workspace, shared })
				.its("body.message.revision")
				.then((revision) =>
					cy.call(api + "save_layout", {
						workspace,
						shared,
						revision,
						patch: { "user-heading": fields },
					})
				);
		cy.call(api + "create_dashboard", { title: workspace, public: 1 });
		update(1, { kind: "header", title: "Initial heading", accent: "red" });
		update(0, { accent: "green" });
		update(1, { title: "Updated heading", accent: "blue" });
		cy.openDesk("/app/" + workspace.toLowerCase().replaceAll(" ", "-"));
		cy.contains('.dx-widget[data-accent="green"] h4', "Updated heading").should("be.visible");
		menu("Customize for Me");
		cy.get('.dx-controls [aria-label="Reset Widget"]').click();
		cy.contains('.dx-widget[data-accent="blue"] h4', "Updated heading").should("be.visible");
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
		cy.reload();
		cy.contains('.dx-widget[data-accent="blue"] h4', "Updated heading").should("be.visible");
	});

	it("keeps the icon menu above the editor and shows configured cards before all sources load", () => {
		const selector = "#page-Workspaces .dx-dashboard-menu:visible";
		cy.get(selector).should("have.attr", "title", "Dashboard");
		cy.get(selector)
			.should(($button) => expect($button.text().trim()).to.eq(""))
			.find("svg")
			.should("be.visible");
		let release;
		const pending = new Cypress.Promise((resolve) => {
			release = resolve;
		});
		cy.intercept("**/dinext_common.dinext_dashboard.api.get_catalog", () => pending).as("sources");
		menu("Customize for Me");
		cy.get(".dx-toolbar").should("be.visible");
		for (const label of ["Add Widget", "Add Section", "Reset Dashboard", "Cancel", "Save"]) {
			cy.contains(".dx-toolbar button", label).find("svg use").should("have.length", 1);
		}
		cy.get(selector).click({ scrollBehavior: false });
		cy.get(selector)
			.siblings(".dropdown-menu")
			.find(".dropdown-item:visible")
			.should(($items) => {
				expect($items.length).to.be.greaterThan(0);
				for (const item of $items) {
					expect(item.querySelector("svg use"), item.innerText).to.exist;
					const box = item.getBoundingClientRect();
					const top = item.ownerDocument.elementFromPoint(
						box.left + box.width / 2,
						box.top + box.height / 2
					);
					expect(item.contains(top), item.innerText).to.be.true;
				}
			});
		cy.get(selector).click({ scrollBehavior: false });
		cy.contains(".dx-toolbar button", "Add Widget").click();
		cy.get(".dx-catalog[aria-busy]").should("be.visible");
		cy.get(".modal.show [data-fieldname=kind] select").select("number_card");
		cy.window().then((win) => {
			const records = win.frappe.workspace.dashboard.records.filter((r) => r.kind === "number_card");
			if (records.length) {
				cy.get('.dx-card[data-kind="number_card"]')
					.first()
					.should("contain", records[0].title)
					.find('[aria-label="Preview"]')
					.should("be.visible");
			}
			cy.then(() => release());
		});
		cy.wait("@sources", { responseTimeout: 60000 });
		cy.get(".dx-catalog").should("not.have.attr", "aria-busy");
		cy.get(".dx-card").should("have.length.lessThan", 60);
		cy.get(".modal.show [data-fieldname=kind] select").should("have.value", "number_card");
		cy.window().then((win) => win.cur_dialog.hide());
		cy.get(".dx-catalog").should("not.exist");
	});

	it("restores Desk scrolling after repeated previews and configuration in the catalog", () => {
		const state = (doc) => {
			const root = doc.scrollingElement;
			const header = doc.querySelector(".sticky-top");
			return {
				width: root.scrollWidth,
				height: root.scrollHeight,
				workspaceTop: doc.querySelector("#page-Workspaces .layout-main-section-wrapper").scrollTop,
				headerRight: header.getBoundingClientRect().right,
				margin: header.style.marginRight,
				padding: header.style.paddingRight,
				bodyPadding: doc.body.style.paddingRight,
				overflow: doc.body.style.overflow,
				modalOpen: doc.body.classList.contains("modal-open"),
			};
		};
		const filter = ".modal.show [data-fieldname=kind] select";
		const dialogs = (count) => cy.window().its("frappe.ui.open_dialogs").should("have.length", count);
		const close = () => cy.get(".modal.show .btn-modal-close").last().click({ scrollBehavior: false });
		let initial, locked;
		menu("Customize for Me");
		cy.get(".dx-toolbar").should("be.visible");
		cy.document().then((doc) => {
			initial = state(doc);
		});
		cy.contains(".dx-toolbar button", "Add Widget").click({ scrollBehavior: false });
		dialogs(1);
		cy.get(".dx-catalog", { timeout: 60000 }).should("not.have.attr", "aria-busy");
		cy.get(filter).select("navigation");
		cy.get("body").should("have.class", "modal-open").and("have.css", "overflow", "hidden");
		cy.document().then((doc) => {
			locked = state(doc);
		});
		for (let i = 0; i < 5; i++) {
			cy.get('.dx-card[data-kind="navigation"] [aria-label="Preview"]')
				.eq(i % 2)
				.click({ scrollBehavior: false });
			dialogs(2);
			cy.get('.modal.show [data-fieldname="preview"] .dx-widget').should("be.visible");
			cy.document().should((doc) => expect(state(doc)).to.deep.equal(locked));
			if (i % 2) cy.focused().trigger("keydown", { key: "Escape", which: 27, keyCode: 27 });
			else close();
			cy.get(".modal-backdrop").should("have.length", 1);
			dialogs(1);
			cy.get(filter).should("have.value", "navigation");
			cy.document().should((doc) => expect(state(doc)).to.deep.equal(locked));
		}
		cy.contains('.dx-card[data-kind="navigation"] button', "Configure").click({
			scrollBehavior: false,
		});
		dialogs(2);
		cy.get('.modal.show [data-fieldname="title"] input').should("be.visible");
		close();
		cy.get(".modal-backdrop").should("have.length", 1);
		cy.document().should((doc) => expect(state(doc)).to.deep.equal(locked));
		close();
		cy.get(".modal-backdrop, .dx-catalog").should("not.exist");
		dialogs(0);
		cy.document().should((doc) => expect(state(doc)).to.deep.equal(initial));
	});

	for (const [workspace, steps] of [
		["Dinext", 7],
		["Settings", 4],
	]) {
		it("runs the standard " + workspace + " Workspace Orientation tour", () => {
			if (workspace === "Dinext") {
				cy.call("frappe.client.insert", {
					doc: { doctype: "Task", subject: title + " Workspace Orientation", status: "Open" },
				}).its("body.message.name").then((name) => {
					orientationTask = name;
					cy.call("frappe.desk.form.assign_to.add", {
						doctype: "Task", name, assign_to: JSON.stringify(["Administrator"]),
					});
				});
				cy.reload();
				cy.get('.dinext-dashboard [data-dinext-tour~="personal-lists"]').should("exist");
			} else {
				cy.openDesk("/app/" + workspace.toLowerCase());
			}
			cy.intercept("**/*update_user_status*", { body: { message: true } });
			cy.get(".dinext-dashboard [data-dinext-tour]").should("exist");
			cy.window().then(async (win) => {
				const ui = win.frappe.ui;
				const tour = (ui.currentTourInstance = new ui.OnboardingTour());
				await tour.init({ tour_name: workspace + " Workspace Orientation", start_step: 0 });
				expect(tour.driver_steps).to.have.length(steps);
			});
			for (let i = 0; i < steps; i++) {
				cy.window().should((win) => {
					const driver = win.frappe.ui.currentTourInstance.driver;
					expect(driver.currentStep).to.eq(i);
					const step = driver.getHighlightedElement();
					expect(step.node.getBoundingClientRect().width).to.be.greaterThan(0);
					// The driver increments its counter before mounting the next popover.
					expect(step.popover?.node?.isConnected).to.be.true;
					const button = step.popover.node.querySelector(".driver-next-btn");
					expect(button?.textContent).to.equal(i === steps - 1 ? "Done" : "Next");
				});
				if (workspace === "Settings" && i === 1) {
					cy.get(".sticky-top").then(($header) => {
						const padding = $header[0].style.paddingBottom;
						$header[0].style.paddingBottom = "42px";
						cy.window()
							.should((win) => {
								const driver = win.frappe.ui.currentTourInstance.driver;
								const target = driver.getHighlightedElement().node.__dinextTourSource;
								const stage = win.document.querySelector(
									"#driver-highlighted-element-stage"
								);
								const gap =
									target.getBoundingClientRect().top - stage.getBoundingClientRect().top;
								expect(gap).to.be.closeTo(driver.options.padding, 2);
							})
							.then(() => {
								$header[0].style.paddingBottom = padding;
							});
					});
				}
				cy.get(".driver-next-btn:visible").last().click({ scrollBehavior: false });
			}
			cy.get(".driver-next-btn:visible, #driver-highlighted-element-stage:visible").should(
				"not.exist"
			);
		});
	}

	it("exposes each navigation card individually and cancels editing", () => {
		cy.call(api + "get_dashboard", { workspace: "Dinext" })
			.its("body.message.widgets")
			.then((rows) => {
				const cards = rows.filter((r) => r.kind === "navigation");
				cy.call(api + "get_catalog", { workspace: "Dinext" })
					.its("body.message")
					.then((catalog) => {
						for (const row of cards)
							expect(catalog.some((item) => item.definition.ref === row.id)).to.be.true;
					});
				cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("have.length", cards.length);
				menu("Customize for Me");
				cy.get(".dx-grid .dx-grid").first().should("be.visible");
				cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("have.length", cards.length);
				cy.get(".dx-grid .dx-grid .grid-stack-item")
					.first()
					.then(($item) => {
						const item = $item[0];
						item.scrollIntoView({ block: "center" });
						const { id, h } = item.gridstackNode;
						const board = item.ownerDocument.defaultView.frappe.workspace.dashboard;
						drag(item.querySelector(".dx-move"), item.clientWidth, 0);
						expect(board.patch[id].x).to.equal(1);
						drag(item.querySelector(".ui-resizable-se"), 0, 64);
						expect(board.patch[id].h).to.equal(h + 2);
					});
				cy.contains(".dx-toolbar button", "Cancel").click();
				cy.get(".dx-toolbar").should("not.exist");
			});
	});
});

describe("Dashboard widget gestures", { scrollBehavior: "center" }, () => {
	const workspace = title + " Widget Gestures";
	const route = "/app/" + workspace.toLowerCase().replaceAll(" ", "-");
	const top = "user-gesture-top";
	const nested = "user-gesture-nested";
	const fixed = "user-gesture-fixed";
	const section = "user-gesture-section";
	const modes = [["Edit Shared Dashboard", 1], ["Customize for Me", 0]];
	const selector = (id) => `.dinext-dashboard .grid-stack-item[gs-id="${id}"]`;
	const tile = (id) => cy.get(selector(id));
	const layout = (shared) => cy.call(api + "get_dashboard", { workspace, shared }).its("body.message");
	let created = false;

	beforeEach(() => {
		cy.viewport(1440, 900);
		cy.login();
		cy.openDesk("/app/dinext");
		cy.call(api + "create_dashboard", { title: workspace, public: 1 }).then(() => { created = true; });
		layout(1).then(({ revision }) => cy.call(api + "save_layout", {
			workspace, revision, shared: 1,
			patch: {
				[top]: {
					kind: "paragraph", title: "Wrapping widget", x: 0, y: 0, w: 8, h: 5, auto_height: true,
					text: "Content wraps as the dashboard widget becomes narrower. ".repeat(16),
				},
				[section]: { kind: "section", title: "Gesture section", x: 0, y: 16, w: 12, columns: 12 },
				[nested]: { kind: "header", title: "Nested widget", parent: section, x: 0, y: 0, w: 4, h: 4 },
				[fixed]: { kind: "header", title: "Fixed widget", x: 9, y: 10, w: 3, h: 4 },
			},
		}));
		cy.openDesk(route);
	});

	afterEach(() => {
		if (!created) return;
		cy.call("frappe.desk.doctype.workspace.workspace.delete_page", {
			page: JSON.stringify({ name: workspace, title: workspace, public: 1 }),
		}).then(() => { created = false; });
	});

	function openEditor(mode) {
		menu(mode);
		cy.get(".dx-toolbar strong").should("have.text", mode);
	}

	function saveAndReload() {
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
		cy.reload();
		tile(top).should("exist");
	}

	function waitForHeight() {
		cy.window().should(({ frappe }) => {
			const view = frappe.workspace.dashboard.view;
			expect(view.pendingHeights.size).to.eq(0);
			expect(view.heightFrame ?? null).to.eq(null);
		});
	}

	function resizeWidth(id, columns, vertical = 0) {
		return cy.get(`${selector(id)} > .ui-resizable-e`).scrollIntoView().should("be.visible").then(([handle]) => {
			const box = handle.getBoundingClientRect();
			const hit = handle.ownerDocument.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
			expect(handle.contains(hit), "width handle receives pointer input").to.eq(true);
			const node = handle.parentElement.gridstackNode;
			const width = node.w + columns;
			const height = node.h;
			drag(handle, columns * node.grid.cellWidth(), vertical);
			expect(node.w, "new width").to.eq(width);
			expect(node.h, "height before recalculating from content").to.eq(height);
			return { width, height };
		});
	}

	it("moves widgets on the page and in a section without opening their settings", () => {
		for (const [mode, shared] of modes) {
			openEditor(mode);
			waitForHeight();
			cy.window().then((win) => cy.spy(win.frappe.workspace.dashboard, "edit").as("editWidget"));
			const moved = new Map();
			for (const [index, id] of [top, nested].entries()) {
				cy.get(`${selector(id)} > .dx-controls .dx-move`).scrollIntoView().should("be.visible").then(([handle]) => {
					const node = handle.closest(".grid-stack-item").gridstackNode;
					const x = node.x;
					drag(handle, node.grid.cellWidth(), 0);
					expect(node.x, "position after dragging").to.eq(x + 1);
					moved.set(id, x + 1);
					// Cypress sends pointer events separately, so replay the click the browser can emit on release.
					handle.click();
				});
				cy.get("@editWidget").its("callCount").should("eq", index);
				cy.window().its("frappe.ui.open_dialogs").should("be.empty");
				cy.get(`${selector(id)} > .dx-controls [aria-label="Edit"]`).click();
				cy.get("@editWidget").its("callCount").should("eq", index + 1);
				cy.window().its("frappe.ui.open_dialogs").should("have.length", 1);
				cy.get(".modal.show [data-fieldname=x] input").should(($input) => {
					expect(Number($input.val())).to.eq(moved.get(id));
				});
				cy.get(".modal.show .btn-modal-close").click();
				cy.get(".modal.show, .modal-backdrop").should("not.exist");
			}
			saveAndReload();
			layout(shared).its("widgets").should((widgets) => {
				for (const [id, x] of moved) expect(widgets.find((row) => row.id === id).x).to.eq(x);
			});
		}
	});

	it("resizes content-height widgets horizontally and keeps the saved manual height", () => {
		for (const [mode, shared] of modes) {
			openEditor(mode);
			waitForHeight();
			let initialHeight, narrowHeight, finalWidth, sectionWidth;
			cy.window().then((win) => win.frappe.ui.set_theme("light"));
			cy.get("html").should("have.attr", "data-theme", "light");
			resizeWidth(top, -3, 64).then(({ height }) => { initialHeight = height; });
			tile(top).should(([item]) => {
				expect(item.gridstackNode.h, "height of wrapped content").to.be.greaterThan(initialHeight);
			}).then(([item]) => { narrowHeight = item.gridstackNode.h; });
			cy.window().then((win) => win.frappe.ui.set_theme("dark"));
			cy.get("html").should("have.attr", "data-theme", "dark");
			resizeWidth(top, 2).then(({ width }) => { finalWidth = width; });
			tile(top).should(([item]) => {
				expect(item.gridstackNode.h, "height after widening").to.be.lessThan(narrowHeight);
			});
			resizeWidth(section, -1).then(({ width }) => { sectionWidth = width; });
			saveAndReload();
			layout(shared).its("widgets").should((widgets) => {
				expect(widgets.find((row) => row.id === top)).to.include({ w: finalWidth, h: 5, auto_height: true });
				expect(widgets.find((row) => row.id === section).w).to.eq(sectionWidth);
			});
		}
	});

	it("keeps manual height resizing for fixed-height widgets", () => {
		openEditor("Edit Shared Dashboard");
		cy.get(`${selector(fixed)} > .ui-resizable-se`).scrollIntoView().should("be.visible").then(([handle]) => {
			const node = handle.parentElement.gridstackNode;
			const height = node.h;
			drag(handle, 0, 64);
			expect(node.h, "manual height after resizing").to.eq(height + 2);
		});
		cy.contains(".dx-toolbar button", "Cancel").click();
		cy.get(".dx-toolbar").should("not.exist");
	});
});
