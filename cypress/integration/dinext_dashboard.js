const api = "dinext_common.dinext_dashboard.api.";
const title = "Dashboard UI " + Date.now();
const name = title + "-Administrator";
const sharedTitle = title + " Shared";
const settingsTitle = title + " Settings";
const path = "/app/private/" + title.toLowerCase().replaceAll(" ", "-");
const menu = (label) => {
	cy.get("#page-Workspaces .dx-dashboard-menu:visible")
		.should("have.attr", "aria-label")
		.and("not.be.empty");
	cy.get("#page-Workspaces .dx-dashboard-menu:visible").click({ scrollBehavior: false });
	cy.contains("#page-Workspaces .dropdown-item:visible", label).click({ scrollBehavior: false });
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

describe("Dinext Dashboard", { scrollBehavior: "center" }, () => {
	beforeEach(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("be.visible");
	});

	after(() => {
		cy.login();
		cy.openDesk("/app/dinext");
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

	it("keeps native pages opt-in and saves personal widgets without changing Workspace content", () => {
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
		menu("Enable Dashboard");
		cy.get(".dinext-dashboard").should("be.visible");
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
		cy.call(api + "set_enabled", { workspace: name, enabled: 0 });
		cy.reload();
		cy.get(".editor-js-container").should("be.visible");
		cy.get(".dinext-dashboard").should("not.exist");
		cy.call(api + "set_enabled", { workspace: name, enabled: 1 });
		cy.reload();
		cy.contains(".dinext-dashboard h4", "Personal heading").should("be.visible");
	});

	it("hides only widget tabs in dashboard settings and restores them for native Workspaces", () => {
		const widgets = ["number_cards", "charts", "shortcuts", "links", "quick_lists", "custom_blocks"];
		const checkTabs = (workspace, native) => {
			cy.window().should(({ cur_frm: frm }) => {
				expect(frm?.docname).to.eq(workspace);
				const tab = (field) => frm.fields_dict[field].tab.tab_link;
				expect(tab("title")).to.be.visible;
				expect(tab("roles")).to.be.visible;
				for (const field of widgets) {
					expect(tab(field).is(":visible"), field).to.eq(native);
				}
				expect(frm.get_active_tab().wrapper).to.be.visible;
			});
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
		cy.get(selector).click({ scrollBehavior: false });
		cy.get(selector)
			.siblings(".dropdown-menu")
			.find(".dropdown-item:visible")
			.should(($items) => {
				expect($items.length).to.be.greaterThan(0);
				for (const item of $items) {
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

	for (const [workspace, steps] of [
		["Dinext", 7],
		["Settings", 4],
	]) {
		it("runs the standard " + workspace + " Workspace Orientation tour", () => {
			if (workspace !== "Dinext") cy.openDesk("/app/" + workspace.toLowerCase());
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
					expect(
						driver.getHighlightedElement().node.getBoundingClientRect().width
					).to.be.greaterThan(0);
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
