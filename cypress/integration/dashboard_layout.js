import { api, drag, menu } from "../support/dashboard";

const title = "Dashboard Layout " + Date.now();
const sectionTitle = title + " Sections";
const layoutTypesTitle = title + " Layout Types";
const heightTitle = title + " Content Height";
const heightBlock = heightTitle + " HTML";

describe("Dinext Dashboard", { scrollBehavior: "center" }, () => {
	beforeEach(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("be.visible");
	});

	after(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		for (const page of [sectionTitle, layoutTypesTitle, heightTitle]) {
			cy.call("frappe.desk.doctype.workspace.workspace.delete_page", {
				page: JSON.stringify({ name: page, public: 1, title: page }),
			}, { failOnStatusCode: false });
		}
		cy.call("frappe.client.delete", { doctype: "Custom HTML Block", name: heightBlock }, { failOnStatusCode: false });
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
