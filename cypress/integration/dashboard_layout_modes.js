import { dismissKanbanNotices } from "../support/desk-notices";

const api = "dinext_common.dinext_dashboard.api.";
const dashboard = ".dinext-dashboard .dinext-workspace-hub";
const tile = (id) => `[data-widget-id="user-${id}"]`;

describe("Dashboard layout across modes", () => {
	let fixture;

	before(() => {
		cy.task("dashboardSidebarSeed", null, { timeout: 180000, log: false }).then((value) => {
			fixture = value;
		});
	});

	after(() => {
		if (fixture) cy.task("dashboardSidebarCleanup", fixture.tag, { timeout: 180000 });
	});

	function open() {
		cy.intercept({ pathname: "/api/method/frappe.desk.doctype.event.event.get_events" }, { body: { message: [] } });
		cy.login(fixture.other, fixture.password);
		cy.openDesk(fixture.catalog_path);
	}

	function getLayout(shared = 1) {
		return cy.call(api + "get_dashboard", { workspace: fixture.catalog, shared }).its("body.message");
	}

	function saveLayout(rows) {
		getLayout().then(({ revision, widgets }) => {
			const patch = Object.fromEntries(widgets.map(({ id }) => [id, { removed: true }]));
			cy.call(api + "save_layout", {
				workspace: fixture.catalog, revision, shared: 1, patch: { ...patch, ...rows },
			});
		});
		cy.reload();
	}

	function edit(mode) {
		openDashboard(true, mode === "Edit Shared Dashboard");
		cy.get(".dx-toolbar strong").should("have.text", mode);
	}

	function openDashboard(editing = false, shared = false) {
		cy.get(dashboard).should("exist");
		cy.window().should(({ frappe }) => {
			expect(frappe.workspace?.dashboard?.open).to.be.a("function");
		}).then(({ frappe }) => frappe.workspace.dashboard.open(editing, shared));
	}

	function waitForLayout() {
		cy.get(dashboard).find('[aria-busy="true"]').should("not.exist");
		cy.window().then(async (win) => {
			await win.document.fonts.ready;
			await new Cypress.Promise((resolve) => win.requestAnimationFrame(() => win.requestAnimationFrame(resolve)));
		});
		cy.window().its("frappe.workspace.dashboard.view").should((view) => {
			expect(view.pendingHeights.size).to.eq(0);
			expect(view.heightFrame ?? null).to.be.null;
		});
	}

	function boxes(root, ids) {
		const origin = root.getBoundingClientRect();
		return ids.map((id) => {
			const rect = root.querySelector(tile(id)).getBoundingClientRect();
			return [rect.x - origin.x, rect.y - origin.y, rect.width, rect.height].map(Math.round);
		});
	}

	function checkSectionWidth(root, id) {
		const section = root.querySelector(tile(id));
		const tileContent = section.closest(".grid-stack-item-content");
		for (const row of [tileContent, ...section.querySelectorAll(".grid-stack-item-content")]) {
			expect(row.scrollWidth, "section or card content width").to.be.at.most(row.clientWidth + 1);
		}
	}

	function restrictedRow() {
		return {
			"user-before": { kind: "header", title: "Before fixture", x: 0, y: 0, w: 4, h: 4 },
			"user-restricted": {
				kind: "paragraph", title: "Restricted fixture", x: 4, y: 0, w: 4, h: 4,
				roles: [fixture.role], text: "Synthetic restricted body",
			},
			"user-after": { kind: "header", title: "After fixture", x: 8, y: 0, w: 4, h: 4 },
		};
	}

	it("keeps adjacent sections separate in the runtime and both editors", () => {
		cy.viewport(1440, 900);
		open();
		saveLayout({
			"user-analytics": { kind: "section", title: "Analytics fixture", columns: 12 },
			"user-metric": { kind: "header", title: "Metric fixture", parent: "user-analytics", x: 0, y: 0, w: 12, h: 5 },
			"user-plot": {
				kind: "header", title: "Plot fixture", parent: "user-analytics", x: 0, y: 5, w: 12, h: 9,
				auto_height: true,
			},
			"user-employees": { kind: "section", title: "Employees fixture", columns: 1 },
			"user-directory": { kind: "header", title: "Directory fixture", parent: "user-employees", h: 4 },
		});
		const geometry = ["analytics", "employees", "metric", "plot", "directory"];
		const check = (baseline) => cy.get(dashboard).should(([$root]) => {
			const actual = boxes($root, geometry);
			const [, analyticsTop, , analyticsHeight] = actual[0];
			expect(actual[1][1], "next section starts below Analytics").to.be.at.least(analyticsTop + analyticsHeight - 1);
			checkSectionWidth($root, "analytics");
			checkSectionWidth($root, "employees");
			if (baseline) expect(actual, "dashboard geometry").to.deep.eq(baseline);
		});
		const growPlot = () => {
			cy.get(`${dashboard} ${tile("plot")} h4`).then(([$plot]) => { $plot.style.height = "350px"; });
			waitForLayout();
		};
		for (const direction of ["ltr", "rtl"]) {
			cy.document().then((document) => { document.documentElement.dir = direction; });
			openDashboard();
			growPlot();
			check().then(([$root]) => {
				const baseline = boxes($root, geometry);
				for (const mode of ["Edit Shared Dashboard", "Customize for Me"]) {
					edit(mode);
					growPlot();
					check(baseline);
					cy.get('.dx-toolbar button[aria-label="Cancel"]').click();
					cy.get(".dx-toolbar").should("not.exist");
				}
			});
		}
		cy.document().then((document) => { document.documentElement.dir = "ltr"; });
		openDashboard();
		cy.get(tile("metric")).then(([widget]) => {
			const document = widget.ownerDocument;
			const scrollport = document.createElement("div");
			scrollport.style.overflowX = "auto";
			const table = scrollport.appendChild(document.createElement("table"));
			table.style.minWidth = `${widget.clientWidth + 100}px`;
			const row = table.insertRow();
			row.insertCell().textContent = "First column";
			const last = row.insertCell();
			last.textContent = "Last column";
			last.style.textAlign = "right";
			widget.append(scrollport);
			expect(scrollport.scrollWidth).to.be.greaterThan(scrollport.clientWidth);
			scrollport.scrollLeft = scrollport.scrollWidth;
			expect(scrollport.scrollLeft).to.be.greaterThan(0);
			expect(last.getBoundingClientRect().right).to.be.at.most(scrollport.getBoundingClientRect().right + 1);
			scrollport.remove();
		});
	});

	it("fits automatic cards in every mode and resets just the personal spacing", () => {
		cy.viewport(1440, 900);
		open();
		const link = (title) => ({
			kind: "navigation", title, target_type: "URL", target: "https://example.test", parent: "user-links",
		});
		saveLayout({
			"user-links": { kind: "section", title: "Links fixture", columns: 5, spacing: "compact" },
			"user-start": link("Start"),
			"user-end": link("End"),
		});
		const measure = (token) => {
			waitForLayout();
			return cy.get(dashboard).should(([root]) => {
				const [section, first, second] = boxes(root, ["links", "start", "end"]);
				const gap = parseFloat(root.ownerDocument.defaultView.getComputedStyle(root).getPropertyValue(token));
				expect(first[1]).to.eq(second[1]);
				expect(first[2]).to.be.closeTo(second[2], 1);
				expect(Math.abs(second[0] - first[0]) - first[2]).to.be.closeTo(gap, 1);
				expect(first[2] + second[2] + gap).to.be.closeTo(section[2], 2);
				checkSectionWidth(root, "links");
			});
		};
		measure("--margin-xs").then(([root]) => {
			const base = boxes(root, ["links", "start", "end"]);
			for (const mode of ["Edit Shared Dashboard", "Customize for Me"]) {
				edit(mode);
				measure("--margin-xs").should(([current]) => {
					expect(boxes(current, ["links", "start", "end"])).to.deep.eq(base);
				});
				cy.get('.dx-toolbar button[aria-label="Cancel"]').click();
				cy.get(".dx-toolbar").should("not.exist");
			}
		});
		const change = (initial, next) => {
			edit("Customize for Me");
			cy.get(tile("links")).closest(".grid-stack-item").find('.dx-section-controls button[aria-label="Edit"]').click();
			cy.get('.modal.show [data-fieldname="spacing"] select').should("have.value", initial).select(next);
			cy.get(".modal.show .modal-footer .btn-primary").click();
			cy.get(".modal.show").should("not.exist");
			cy.contains(".dx-toolbar button", "Save").click();
			cy.get(".dx-toolbar").should("not.exist");
		};
		change("inherit", "spacious");
		measure("--margin-lg");
		change("spacious", "inherit");
		measure("--margin-xs");
		edit("Customize for Me");
		cy.viewport(420, 850);
		cy.get(tile("start")).closest(".grid-stack-item").find(".dx-move").should("not.be.visible");
		cy.get(dashboard).should(([root]) => checkSectionWidth(root, "links"));
		cy.viewport(1440, 900);
		cy.get(tile("start")).closest(".grid-stack-item").find(".dx-move").should("be.visible");
		measure("--margin-xs");
		cy.get('.dx-toolbar button[aria-label="Cancel"]').click();
		cy.get(".dx-toolbar").should("not.exist");
		getLayout(0).its("widgets").should((rows) => {
			expect(rows.find(({ id }) => id === "user-links")).to.include({
				spacing: "compact", inherit_spacing: true, columns: 5,
			});
		});
	});

	it("keeps empty and disabled widget settings in their own areas", () => {
		cy.viewport(1440, 900);
		open();
		saveLayout({
			"user-group": { kind: "section", title: "Lists fixture", columns: 5 },
			"user-link": {
				kind: "navigation", title: "Visible fixture", parent: "user-group",
				target_type: "URL", target: "https://example.test",
			},
			"user-empty": {
				kind: "liked", title: "Empty list fixture", parent: "user-group",
				list_sources: [{ doctype: "Note", filters: [["Note", "name", "=", fixture.tag]] }],
			},
			"user-disabled": {
				kind: "navigation", title: "Disabled link fixture", parent: "user-group", disabled: true,
				target_type: "URL", target: "https://example.test",
			},
		});
		const editedTile = (name) => `${dashboard} [gs-id="user-${name}"]`;
		const form = '.modal.show:has([data-fieldname="title"])';
		dismissKanbanNotices();
		cy.get(tile("link")).should("be.visible");
		cy.get(editedTile("empty")).should("not.exist");
		cy.get(editedTile("disabled")).should("not.exist");
		for (const mode of ["Edit Shared Dashboard", "Customize for Me"]) {
			edit(mode);
			cy.get(".dx-toolbar").should("not.contain.text", "Empty Widgets");
			if (mode === "Edit Shared Dashboard") {
				cy.get(editedTile("disabled")).within(() => {
					cy.get(".dx-unavailable").should("exist");
					cy.get("a").should("not.exist");
					cy.get('button[aria-label="Edit"]').should("be.visible");
				});
			} else {
				cy.get(editedTile("disabled")).should("not.exist");
			}
			cy.get(editedTile("empty")).within(() => {
				cy.contains(".dx-controls-title", "Empty list fixture").should("be.visible");
				cy.get('button[aria-label="Edit"]').click();
			});
			cy.get(form).should(([modal]) => {
				const { frappe } = modal.ownerDocument.defaultView;
				expect(frappe.ui.open_dialogs.some((dialog) => dialog.$wrapper[0] === modal),
					"widget dialog completed its opening transition").to.eq(true);
			});
			cy.get(`${form} [data-fieldname="title"] input`).should("have.value", "Empty list fixture");
			cy.get(`${form} .btn-modal-close`).click();
			cy.get(form).should("not.exist");
			cy.get('.dx-toolbar button[aria-label="Cancel"]').click();
			cy.get(".dx-toolbar").should("not.exist");
			cy.get(editedTile("empty")).should("not.exist");
		}
	});

	it("offers restricted widget settings without fetching or rendering its content", () => {
		open();
		saveLayout(restrictedRow());
		edit("Edit Shared Dashboard");
		getLayout().its("widgets").should((rows) => {
			const restricted = rows.find(({ id }) => id === "user-restricted");
			expect(restricted).to.include({ x: 4, unavailable: true });
			expect(restricted).to.have.property("settings");
			expect(restricted).not.to.have.property("data");
			expect(JSON.stringify(restricted)).not.to.include("Synthetic restricted body");
		});
		cy.get(`${dashboard} ${tile("restricted")}`).closest(".grid-stack-item")
			.find('button[aria-label="Edit"]').should("be.visible").click();
		cy.get('.modal.show [data-fieldname="title"] input').should("have.value", "Restricted fixture");
		cy.get('.modal.show [data-fieldname="text"]').should("not.exist");
		cy.contains(dashboard, "Synthetic restricted body").should("not.exist");
	});

	it("fills a restricted position only in the runtime", () => {
		open();
		saveLayout(restrictedRow());
		cy.get(`${dashboard} ${tile("restricted")}`).should("not.exist");
		cy.get(`${dashboard} ${tile("after")}`).closest(".grid-stack-item").should(([$tile]) => {
			expect($tile.gridstackNode).to.include({ x: 4, y: 0, w: 4, h: 4 });
		});
		getLayout().its("widgets").should((rows) => {
			expect(rows.find(({ id }) => id === "user-after")).to.include({ x: 8, y: 0, w: 4, h: 4 });
		});
	});
});
