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
		cy.get(".search-dialog:visible .search-input").clear().type("договорами");
		cy.wait("@globalSearch");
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
	it("opens the child settings dashboard and resolves installed configuration forms", () => {
		cy.login();
		cy.openDesk("/app/corporate-portal");
		const root = "#page-Workspaces .dinext-dashboard";
		cy.get(root).find('a[href*="dinext-organization-chart-settings"]').should("be.visible");
		cy.get(root).find('a[href*="global-search-settings"]').should("exist");
		cy.get(root).find('a[href*="fuzzy-search-settings"]').should("exist");
		cy.viewport(390, 844);
		cy.get(root).should("be.visible");
	});
});
