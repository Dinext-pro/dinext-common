function dismissKanbanNotice() {
	cy.window().then((win) => {
		// The unrelated Kanban permission notice can finish animating after the last AJAX request.
		const closeNotice = () => {
			const dialog = win.frappe.msg_dialog;
			if (dialog?.$wrapper?.is(":visible") && dialog.msg_area?.text().includes("Kanban Board")) {
				dialog.hide();
			}
		};
		win.$(win.document).off("shown.bs.modal.portalDesk").on("shown.bs.modal.portalDesk", closeNotice);
		closeNotice();
	});
}

describe("Portal search and live Desk announcements", () => {
	let fixture;
	before(() => cy.task("portalDeskSeed").then((value) => { fixture = value; }));
	after(() => cy.task("portalDeskCleanup"));

	function openDesk() {
		cy.login(fixture.reader, fixture.password);
		cy.visit("/app/note/" + encodeURIComponent(fixture.article));
		cy.window().its("cur_frm.doc.name").should("eq", fixture.article);
		cy.window().then(win => win.frappe.after_ajax());
		dismissKanbanNotice();
	}

	it("links the standard settings to language profiles and installed provider switches", () => {
		cy.login(fixture.manager, fixture.password);
		cy.visit("/app/global-search-settings");
		dismissKanbanNotice();
		cy.window().its("cur_frm.doctype").should("eq", "Global Search Settings");
		cy.window().then(win => win.frappe.after_ajax());
		cy.contains(".page-head:visible button:visible", "Fuzzy Search Settings").click({ scrollBehavior: "center" });
		cy.window().its("cur_frm.doctype").should("eq", "Fuzzy Search Settings");
		cy.window().should(win => {
			const frm = win.cur_frm;
			expect(frm.doc.language_profiles[0].language).to.eq("ru");
			expect(frm.doc.language_profiles[0].search_mode).to.eq("Dictionary");
			expect(frm.fields_dict.sources).not.to.exist;
			expect(frm.fields_dict.providers.grid.df.cannot_add_rows).to.eq(1);
			expect(frm.fields_dict.providers.grid.df.cannot_delete_rows).to.eq(1);
		});
		cy.get('.frappe-control[data-fieldname="providers"] .grid-add-row:visible').should("not.exist");
		cy.get('.frappe-control[data-fieldname="language_profiles"]:visible .grid-add-row:visible')
			.click({ scrollBehavior: "center" });
		cy.window().should(win => {
			const row = win.cur_frm.doc.language_profiles[1];
			if (row.language) expect(row.search_mode).to.be.a("string").and.not.be.empty;
		});
		cy.window().then(win => {
			const row = win.cur_frm.doc.language_profiles[1];
			return win.frappe.model.set_value(row.doctype, row.name, "language", "ja", "Link");
		});
		cy.window().its("cur_frm.doc.language_profiles.1.search_mode").should("eq", "Standard");
		cy.window().then(win => win.cur_frm.reload_doc());
	});

	it("supplements a confirmed query once without sending edits or displaying duplicates", () => {
		openDesk();
		let calls = 0;
		cy.intercept("POST", "**/api/method/dinext_common.portal.desk_search.confirmed_results", req => {
			calls++;
			const hit = (name, heading) => ({
				name, doctype: "Note", rank: 0.95, dinext_title: heading,
				dinext_path: "/app/note/" + name, dinext_excerpt: "Обслуживание",
			});
			req.reply({ body: { message: [hit(fixture.article, fixture.staff), hit(fixture.news, "Related document")] } });
		});
		cy.get("#navbar-search").type("Соловьёвой");
		cy.contains(".awesomplete li", fixture.staff).should("be.visible").then(() => expect(calls).to.eq(0));
		cy.get("#navbar-search").type("{enter}");
		cy.contains(".search-dialog:visible .result-section-link", "Related document").should("be.visible");
		cy.get(".search-dialog:visible .result-section-link:visible").filter((i, el) =>
			el.textContent.includes(fixture.staff)).should("have.length", 1);
		cy.intercept("POST", "**/api/method/frappe.utils.global_search.search").as("edited");
		cy.get(".search-dialog:visible .search-input").clear().type("договорами");
		cy.wait("@edited").then(() => expect(calls).to.eq(1));
		cy.contains(".search-dialog:visible", "Related document").should("not.exist");
	});

	function enterSearch() {
		openDesk();
		cy.get("#navbar-search").should("be.visible").type("Соловьёвой");
		cy.contains(".awesomplete li", fixture.staff).should("be.visible");
		cy.contains(".awesomplete li", fixture.private).should("not.exist");
		cy.contains(".awesomplete li", /Search the portal|Portal Search|Поиск по порталу/i).should("not.exist");
		cy.intercept("POST", "**/api/method/frappe.utils.global_search.search").as("globalSearch");
		cy.get("#navbar-search").type("{enter}");
		cy.wait("@globalSearch").then(({ response }) => {
			expect(response.statusCode).to.equal(200);
			expect(response.body.message.map(row => row.name)).to.include(fixture.article);
			expect(JSON.stringify(response.body)).not.to.include(fixture.private);
		});
		cy.get(".search-dialog:visible .search-input").should("have.value", "Соловьёвой");
	}

	it("opens the standard Global Search dialog on Enter and links to the original", () => {
		enterSearch();
		cy.contains(".search-dialog:visible .result-section-link", fixture.staff)
			.should("have.attr", "href", "/app/note/" + fixture.article);
		cy.get(".search-dialog:visible").should("not.contain", fixture.private);
		cy.location("pathname").should("not.include", "/query-report/");
		cy.contains(".search-dialog:visible .result-section-link", fixture.staff).click();
		cy.get(".search-dialog:visible").should("not.exist");
	});

	it("runs a new inflected query inside the same dialog without offering a separate report", () => {
		enterSearch();
		cy.window().then(win => {
			const reports = win.frappe.search.utils.get_reports("Portal Search");
			expect(reports.some(item => item.route?.includes("Portal Search"))).to.equal(false);
		});
		// A paste replaces the term in a single input event.
		cy.get(".search-dialog:visible .search-input").should("be.enabled")
			.invoke("val", "договорами").trigger("input");
		cy.wait("@globalSearch").its("response.statusCode").should("eq", 200);
		cy.contains(".search-dialog:visible .result-section-link", fixture.staff).should("be.visible");
		cy.get(".search-dialog:visible").should("not.contain", fixture.private);
	});

	it("preserves parameters when a provider returns a direct suggestion link", () => {
		openDesk();
		const path = "/app/note/" + fixture.article + "?revision=2";
		// An optional provider such as DMS is not installed on Common-only CI.
		// Model its URL contract on the real authorized Note suggestion.
		cy.intercept("POST", "**/api/method/frappe.desk.search.awesomebar_search", request => {
			request.continue(response => {
				const match = response.body.message.find(item => item.label === fixture.staff);
				if (match) Object.assign(match, { value: path, route: [path] });
			});
		});
		cy.get("#navbar-search").type("Соловьёвой");
		cy.contains(".awesomplete li", fixture.staff).click();
		cy.location("pathname").should("eq", "/app/note/" + fixture.article);
		cy.location("search").should("eq", "?revision=2");
	});

	it("matches ordinary Note inflections with no Dinext mapping and hides a private indexed Note", () => {
		cy.task("portalDeskOrdinaryNotes").then(privateName => {
			openDesk();
			cy.get("#navbar-search").should("be.visible").type("согласованиями");
			cy.contains(".awesomplete li", fixture.staff).should("be.visible");
			cy.contains(".awesomplete li", fixture.private).should("not.exist");
			cy.intercept("POST", "**/api/method/frappe.utils.global_search.search").as("ordinary");
			cy.get("#navbar-search").type("{enter}");
			cy.wait("@ordinary").then(({ response }) => {
				expect(response.statusCode).to.equal(200);
				const notes = response.body.message.filter(item => item.doctype === "Note");
				expect(notes.filter(item => item.name === fixture.article)).to.have.length(1);
				expect(JSON.stringify(response.body)).not.to.include(privateName);
				expect(JSON.stringify(response.body)).not.to.include(fixture.private);
			});
			cy.contains(".search-dialog:visible .result-section-link", fixture.staff)
				.should("have.attr", "href", "/app/note/" + fixture.article);
			cy.get(".search-dialog:visible").should("not.contain", fixture.private);
		});
	});

	it("updates and withdraws a published announcement in an open mobile tab", () => {
		cy.task("portalDeskSetPublic", [0, 0]);
		cy.viewport(390, 844);
		cy.login(fixture.reader, fixture.password);
		cy.visit("/app/note/" + encodeURIComponent(fixture.article));
		cy.get("[data-dinext-live-announcement]").should("exist").and("not.be.visible");
		cy.window().its("frappe.realtime.socket.connected").should("eq", true);
		cy.window().then((win) => { win.portalOpenTab = true; });
		cy.task("portalDeskSetPublic", [1, 0]);
		cy.contains("[data-dinext-live-announcement] a", fixture.news, {timeout: 5000});
		dismissKanbanNotice();
		cy.get("[data-dinext-live-announcement] a").should("be.visible");
		cy.get("[data-dinext-live-announcement] button").click();
		cy.get("[data-dinext-live-announcement]").should("not.be.visible");
		cy.task("portalDeskSetPublic", [1, 0]);
		cy.contains("[data-dinext-live-announcement] a", fixture.news, {timeout: 5000});
		dismissKanbanNotice();
		cy.get("[data-dinext-live-announcement] a").should("be.visible");
		cy.task("portalDeskSetPublic", [1, 1]);
		cy.get("[data-dinext-live-announcement]", {timeout: 5000}).should("not.be.visible");
		cy.task("portalDeskSetPublic", [1, 0]);
		cy.contains("[data-dinext-live-announcement] a", fixture.news, {timeout: 5000});
		dismissKanbanNotice();
		cy.get("[data-dinext-live-announcement] a").should("be.visible");
		cy.task("portalDeskSetPublic", [0, 0]);
		cy.get("[data-dinext-live-announcement]", {timeout: 5000}).should("not.be.visible");
		cy.window().its("portalOpenTab").should("eq", true);
	});

	it("keeps the announcement out of responses for users outside the audience", () => {
		cy.task("portalDeskSetPublic", [1, 0]);
		cy.login(fixture.other, fixture.password);
		cy.visit("/app/note/" + encodeURIComponent(fixture.article));
		cy.get("[data-dinext-live-announcement]").should("exist").and("not.be.visible");
		cy.request("/api/method/dinext_common.portal.announcements.current")
			.then(({ body }) => expect(body.message).not.to.exist);
	});
});

describe("Corporate Portal settings", () => {
	const root = '#page-Workspaces .dinext-workspace-hub[data-settings-name="Corporate Portal"]';
	const chartKind = "portal_attendance_chart";
	const reports = ["Desk Attendance", "Workspace Popularity"];

	it("describes the available settings and shows each cabinet once", () => {
		cy.login();
		cy.openDesk("/app/corporate-portal");
		cy.get(root).find('a[href*="dinext-organization-chart-settings"]').scrollIntoView().should("be.visible");
		cy.get(root).find('a[href*="global-search-settings"]').should("exist");
		cy.get(root).find('a[href*="fuzzy-search-settings"]').should("exist");
		const cabinets = root + ' [data-dinext-section="Cabinets"]';
		cy.get(cabinets).find(".dinext-workspace-hub__card").should("have.length", 3);
		for (const workspace of ["my-cabinet", "my-team", "my-company"]) {
			cy.get(cabinets).find(`a[href="/app/${workspace}"]`).should("have.length", 1);
		}
		cy.get(cabinets).find(".dinext-workspace-hub__card").should(($cards) => {
			const firstTop = $cards[0].getBoundingClientRect().top;
			for (const card of $cards) expect(card.getBoundingClientRect().top).to.eq(firstTop);
		});
		cy.get(root).find('[data-widget-id="portal-cabinet-editors"]').should("not.exist");
		cy.get(root).find(".dinext-workspace-hub__card").each(($card) => {
			expect($card.find(".dinext-workspace-hub__card-description").text().trim()).not.to.be.empty;
		});
		cy.get(root).then(($root) => {
			if (!$root.find('[data-kind="number_card"]').length) return;
			cy.get(root).find('[data-kind="number_card"]').should(($metrics) => {
				for (const metric of $metrics) {
					const description = metric.querySelector(":scope > p");
					expect(description?.textContent.trim()).not.to.be.empty;
					expect(description.getBoundingClientRect().bottom).to.be.lte(metric.getBoundingClientRect().bottom);
				}
			});
		});
		cy.viewport(390, 844);
		cy.window().should((win) => {
			expect(win.document.documentElement.scrollWidth).to.be.at.most(win.innerWidth);
		});
		cy.get(cabinets).find('a[href="/app/my-company"]').click();
		cy.location("pathname").should("eq", "/app/my-company");
		cy.get('.dinext-workspace-hub[data-settings-name="My Company"]:visible').should("exist");
	});

	it("draws both charts and puts each report link below its plot", () => {
		let installedReports = false;
		cy.intercept("**/api/method/dinext_common.dinext_dashboard.api.get_dashboard", (request) => {
			const workspace = typeof request.body === "string"
				? new URLSearchParams(request.body).get("workspace") : request.body?.workspace;
			if (workspace !== "Corporate Portal") return;
			request.continue(({ body: { message } }) => {
				installedReports = message.widgets.some((row) => row.kind === chartKind);
				if (installedReports) return;
				// Desk Attendance ships independently. Verify the chart renderer on the Portal-only CI site too.
				const parent = "section-fixture-analytics";
				message.types[chartKind] = { asset: "dinext-portal-attendance-charts.bundle.js" };
				message.widgets.unshift({
					id: parent, kind: "section", title: "Analytics", columns: 12, w: 12, data: { section: "Analytics" },
				}, ...reports.map((title, index) => ({
					id: `report-fixture-${index}`, kind: chartKind, title, parent, w: 6, h: 10,
					description: "Activity over the last seven days.",
					data: {
						chart: {
							type: index ? "bar" : "line",
							data: { labels: ["Monday", "Tuesday"], datasets: [{ name: "Visitors", values: [3, 4] }] },
						},
						report_route: "/app/query-report/" + title.toLowerCase().replaceAll(" ", "-"),
					},
				})));
			});
		});
		cy.login();
		cy.openDesk("/app/corporate-portal");
		cy.window().then((win) => win.frappe.ui.set_theme("light"));
		cy.get(`${root} [data-kind="${chartKind}"]`).should("have.length", 2).each(($widget) => {
			cy.wrap($widget).should(($ready) => {
				const plot = $ready.find(".portal-report-plot")[0];
				const link = $ready.find(".portal-report-link")[0];
				expect(plot).to.exist;
				expect(link).to.exist;
				expect($ready.find("p.small").text().trim()).not.to.be.empty;
				expect(link.pathname).to.include("/app/query-report/");
				expect(link.getBoundingClientRect().top).to.be.gte(plot.getBoundingClientRect().bottom - 1);
			});
		});
		const plot = `${root} [data-kind="${chartKind}"] .portal-report-plot:has(canvas)`;
		cy.get(plot).first().then(($plot) => {
			cy.window().then((win) => {
				const chart = win.echarts.getInstanceByDom($plot[0]);
				win.frappe.ui.set_theme("dark");
				cy.wrap(chart).should("exist");
				cy.window().should((current) => {
					expect(current.echarts.getInstanceByDom($plot[0])).not.to.eq(chart);
				});
			});
		});
		cy.viewport(390, 844);
		cy.window().should((win) => {
			expect(win.document.documentElement.scrollWidth).to.be.at.most(win.innerWidth);
		});
		cy.get(`${root} [data-kind="${chartKind}"]`).should(($cards) => {
			expect($cards[1].getBoundingClientRect().top).to.be.gte($cards[0].getBoundingClientRect().bottom);
		});
		cy.then(() => {
			if (!installedReports) return;
			for (const name of reports) {
				cy.openDesk("/app/corporate-portal");
				const id = "portal-chart-" + name.toLowerCase().replaceAll(" ", "_");
				cy.get(`${root} [data-widget-id="${id}"] .portal-report-link`).click({ scrollBehavior: "center" });
				cy.window().its("frappe.query_report.report_name").should("eq", name);
			}
		});
	});
});
