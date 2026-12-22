const fixtures = "dinext_common.tests.workspace_hub_access_ui";
const hubApi = "dinext_common.dinext_dashboard.api.get_dashboard";
const card = ".dinext-workspace-hub__card";
const history = ".dinext-workspace-hub__page-chip";

context("Dinext Hub destination access", () => {
	let fixture;
	let revocationFixture;

	before(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.call(fixtures + ".seed").its("body.message").then((value) => {
			fixture = value;
		});
		cy.call(fixtures + ".seed").its("body.message").then((value) => {
			revocationFixture = value;
		});
	});

	after(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		for (const value of [fixture, revocationFixture]) {
			if (value) cy.call(fixtures + ".cleanup", { tag: value.tag });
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
		cy.call(hubApi, { workspace: fixture.catalog }).then(({ body }) => {
			const labels = body.message.widgets.filter((row) => row.kind === "navigation").map((row) => row.title);
			expect(labels).to.deep.equal(["External help"]);
		});
	});

	it("applies an administrator's catalog and role edits", () => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.call(hubApi, { workspace: fixture.catalog, shared: 1 }).then(({ body }) => {
			const row = body.message.widgets.find((item) => item.title === "External role card");
			cy.call("dinext_common.dinext_dashboard.api.save_layout", {
				workspace: fixture.catalog, shared: 1, revision: body.message.revision,
				patch: { [row.id]: { title: "Client-configured help", roles: [] } },
			});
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
		cy.call(fixtures + ".revoke", { tag: value.tag });
		cy.window().then((win) => win.frappe.set_route("dinext"));
		cy.location("pathname").should("eq", "/app/dinext");
		cy.get('.dinext-workspace-hub[data-settings-name="Dinext"]').should("not.be.empty");
		cy.window().then((win) => win.frappe.set_route(value.catalog_path.slice("/app/".length)));
		cy.contains(card, "External help").should("be.visible");
		cy.contains(card, "Workspace card").should("not.exist");
		cy.contains(history, value.workspace).should("not.exist");
	});

	it("lets Workspace and System Managers restrict personal changes and keeps content editable", () => {
		cy.viewport(1440, 900);
		const api = "dinext_common.dinext_dashboard.api.set_dashboard_restrictions";
		const fields = ["lock_layout", "lock_add", "lock_remove"];
		const openRestrictions = (user) => {
			cy.login(user, user ? fixture.password : undefined);
			cy.openDesk("/app/dinext");
			cy.window().then((win) => win.frappe.set_route("Form", "Workspace", fixture.catalog));
			cy.contains(".page-head:visible button", "Dashboard Restrictions").click();
		};
		const customize = () => {
			cy.get("#page-Workspaces .dx-dashboard-menu:visible, #page-Workspaces .menu-btn-group button:visible")
				.then(($buttons) => cy.wrap($buttons.filter(".dx-dashboard-menu")[0] || $buttons[0]))
				.click({ scrollBehavior: false });
			cy.window().then((win) =>
				cy.contains("#page-Workspaces .dropdown-item:visible", win.__("Customize for Me"))
					.click({ scrollBehavior: false })
			);
		};
		cy.login();
		cy.openDesk("/app/dinext");
		cy.call(hubApi, { workspace: fixture.catalog, shared: 1 }).its("body.message").then(({ revision, widgets }) => {
			const widget = widgets.find((row) => row.title === "External help");
			cy.call("dinext_common.dinext_dashboard.api.save_layout", {
				workspace: fixture.catalog, shared: 1, revision,
				patch: { [widget.id]: { auto_height: true } },
			});
		});
		cy.call(fixtures + ".grant_workspace_manager", { tag: fixture.tag });
		openRestrictions(fixture.other);
		cy.intercept("POST", "**/" + api).as("restrictions");
		cy.get('.modal.show input[data-fieldname="lock_layout"]').should("not.be.checked").check();
		cy.contains(".modal.show .btn-primary", "Save").click();
		cy.wait("@restrictions").its("response.statusCode").should("eq", 200);
		openCatalog(fixture, fixture.reader);
		customize();
		cy.contains(".dx-toolbar button", "Add Widget").should("be.visible");
		cy.contains(".dx-toolbar button", "Add Section").should("not.exist");

		openRestrictions();
		cy.get('.modal.show input[data-fieldname="lock_layout"]').should("be.checked");
		for (const field of ["lock_add", "lock_remove"]) {
			cy.get(`.modal.show input[data-fieldname="${field}"]`).should("not.be.checked").check();
		}
		cy.contains(".modal.show .btn-primary", "Save").click();
		cy.wait("@restrictions").its("response.statusCode").should("eq", 200);
		cy.reload();
		cy.contains(".page-head:visible button", "Dashboard Restrictions").click();
		for (const field of fields) {
			cy.get(`.modal.show input[data-fieldname="${field}"]`).should("be.checked");
		}

		openCatalog(fixture, fixture.reader);
		cy.call(api, { workspace: fixture.catalog, values: {}, revision: "0" }, { failOnStatusCode: false })
			.its("status")
			.should("eq", 403);
		customize();
		cy.get(".dx-controls").should("exist");
		cy.contains(card, "External help").closest(".grid-stack-item").should("have.class", "dx-fit-height");
		cy.get(".dinext-dashboard .dx-move, .dinext-dashboard .ui-resizable-handle").should("not.exist");
		cy.get('.dx-controls [aria-label="Duplicate"], .dx-controls [aria-label="Remove"]').should("not.exist");
		cy.contains(".dinext-dashboard button", "Add Widget").should("not.exist");
		cy.contains(".dinext-dashboard button", "Add Section").should("not.exist");
		cy.contains(".dx-controls", "External help")
			.find('[aria-label="Edit"]')
			.click({ scrollBehavior: "center" });
		cy.get(".modal.show [data-fieldname=title] input").clear().type("My help");
		for (const field of ["parent", "x", "y", "w", "h", "auto_height"]) {
			cy.get(`.modal.show [data-fieldname="${field}"]`).should("not.exist");
		}
		cy.contains(".modal.show .btn-primary", "Apply").click();
		cy.contains(".dx-controls", "My help").should("exist");
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
		cy.reload();
		cy.contains(card, "My help").should("be.visible");
	});
});
