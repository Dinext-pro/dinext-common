const hubApi = "dinext_common.workspace_hub.get_workspace_hub";
const card = ".dinext-workspace-hub__card";
const history = ".dinext-workspace-hub__page-chip";

context("Dinext Hub destination access", () => {
	let fixture;
	let revocationFixture;

	before(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.task("dashboardAccessSeed", null, { log: false, timeout: 180000 }).then((value) => {
			fixture = value;
		});
		cy.task("dashboardAccessSeed", null, { log: false, timeout: 180000 }).then((value) => {
			revocationFixture = value;
		});
	});

	after(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		for (const value of [fixture, revocationFixture]) {
			if (value) cy.task("dashboardAccessCleanup", value.tag, { timeout: 180000 });
		}
	});

	const openCatalog = (value, user) => {
		cy.login(user, value.password);
		cy.openDesk(value.catalog_path);
		cy.contains(card, "External help", { timeout: 30000 }).should("be.visible");
	};

	it("shows the configured links only to users who can open them", () => {
		openCatalog(fixture, fixture.reader);
		cy.get("#page-Workspaces .dx-dashboard-menu:visible").siblings(".dropdown-menu")
			.should("not.contain", "Export Dashboard").and("not.contain", "Import Dashboard");
		for (const method of ["export_dashboard", "preview_dashboard_import", "import_dashboard"]) {
			cy.call("dinext_common.dinext_dashboard.api." + method, {
				workspace: fixture.catalog, package: "{}", revision: "test",
			}, {failOnStatusCode: false}).its("status").should("eq", 403);
		}
		cy.contains(card, "Page card").should("be.visible");
		cy.contains(card, "Page URL card").should("be.visible");
		cy.contains(card, "Project record card").should("be.visible").click();
		cy.location("pathname").should("include", "/app/project/");

		openCatalog(fixture, fixture.other);
		cy.contains(card, "Workspace card").should("not.exist");
		cy.contains(card, "Page card").should("not.exist");
		cy.contains(card, "Page URL card").should("not.exist");
		cy.contains(card, "Project record card").should("not.exist");
		cy.contains(card, "External role card").should("not.exist");
		cy.contains("h3", "Hub empty section").should("not.exist");
		cy.call(hubApi, { settings_name: fixture.catalog }).then(({ body }) => {
			const labels = body.message.sections.flatMap((section) => section.items.map((item) => item.label));
			expect(labels).to.deep.equal(["External help"]);
		});
	});

	it("applies an administrator's catalog and role edits", () => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.call("frappe.client.get", { doctype: "Dinext Workspace Settings", name: fixture.catalog }).then(({ body }) => {
			const doc = body.message;
			const row = doc.items.find((item) => item.label === "External role card");
			row.label = "Client-configured help";
			row.required_role = "";
			cy.call("frappe.client.save", { doc });
		});
		openCatalog(fixture, fixture.other);
		cy.contains(card, "Client-configured help").should("be.visible");
	});

	it("removes a revoked destination from cards and both histories in the same session", () => {
		const value = revocationFixture;
		openCatalog(value, value.reader);
		cy.contains(history, value.workspace).should("be.visible");
		cy.contains(card, "Workspace card").click();
		cy.location("pathname").should("eq", value.workspace_path);
		cy.get(".custom-block-widget-box").should("not.exist");
		cy.window().then((win) => win.frappe.set_route(value.catalog_path.slice("/app/".length)));
		cy.get(history, { timeout: 30000 }).should((links) => {
			const destinations = [...links].filter((link) => link.textContent.trim() === value.workspace);
			expect(destinations).to.have.length(2);
		});
		cy.task("dashboardAccessRevoke", value.tag, { timeout: 180000 });
		cy.window().then((win) => win.frappe.set_route("dinext"));
		cy.location("pathname").should("eq", "/app/dinext");
		cy.get('.dinext-workspace-hub[data-settings-name="Dinext"]').should("not.be.empty");
		cy.window().then((win) => win.frappe.set_route(value.catalog_path.slice("/app/".length)));
		cy.contains(card, "External help").should("be.visible");
		cy.contains(card, "Workspace card").should("not.exist");
		cy.contains(history, value.workspace).should("not.exist");
	});
});
