describe("My personal data in Desk and on the website", () => {
	const page = "/app/my-personal-data";
	const summary = "/api/method/dinext_common.infosec.personal_data.get_summary";
	const webForm = "frappe.website.doctype.web_form.web_form.accept";
	const requestMethod = "dinext_common.infosec.privacy_export.request_export";
	const downloadMethod = "dinext_common.infosec.privacy_export.download";
	let fixture;

	before(() => {
		cy.task("infosecPrivacySeed", null, { timeout: 180000 }).then((value) => {
			fixture = value;
		});
	});
	after(() => cy.task("infosecPrivacyCleanup", null, { timeout: 180000 }));

	function login(role) {
		cy.login(fixture.users[role], fixture.password);
	}

	it("opens the Desk notice and menu, records decisions and shows the exact terms in history", () => {
		login("desk");
		cy.intercept("GET", "/api/method/dinext_common.infosec.personal_data.get_consent_history*").as("consentHistory");
		cy.visit("/app");
		cy.location("pathname").should("eq", page);
		cy.wait("@consentHistory").its("response.headers.cache-control").should("include", "no-store");
		const policy = `section[data-consent-policy="${fixture.profiles[0].policy}"]`;
		cy.get(policy).contains("button", "Give consent").click();
		cy.get(policy).contains("Consent given");
		cy.get(policy).contains("button", "Withdraw consent").click();
		cy.get(policy).contains("Consent withdrawn");
		const history = "[data-personal-data-history]";
		cy.get(history).contains("Consent given");
		cy.get(history).contains("Consent withdrawn");
		cy.get(history).contains("button", "View terms").first().click();
		cy.contains(".modal.show", "Synthetic terms").should("be.visible");
		cy.window().its("cur_dialog.display").should("eq", true);
		cy.get(".modal.show .btn-modal-close").click();
		cy.get(".modal.show").should("not.exist");
		for (const theme of ["dark", "light"]) {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
			cy.get(policy).contains("button", "Give consent").should("be.visible");
		}
		cy.window().its("frappe.boot.navbar_settings.settings_dropdown").should((items) => {
			expect(items.filter((item) => item.route === page)).to.have.length(1);
		});
		cy.get(".dropdown-navbar-user [data-toggle=dropdown]").click();
		cy.contains("#toolbar-user a", "My Personal Data").should("be.visible").should(($link) => {
			expect(new URL($link[0].href).pathname).to.eq(page);
		});
		cy.visit("/privacy-consents");
		cy.location("pathname").should("eq", page);
	});

	it("creates and downloads only the current subject's managed data inside Desk", () => {
		login("desk");
		cy.visit(page);
		cy.contains(".nav-link", "Personal Data Downloads").click();
		cy.intercept("POST", "/api/method/" + requestMethod).as("deskRequest");
		cy.contains("button", "Request Data").click();
		cy.wait("@deskRequest").then(({ response }) => {
			expect(response.statusCode).to.eq(200);
			return cy.task("infosecPrivacyGenerate", response.body.message, { timeout: 180000 });
		});
		cy.contains("button", "Refresh").click();
		cy.intercept("GET", `/api/method/${downloadMethod}*`).as("personalDownload");
		cy.contains("button", "Download JSON").click();
		cy.wait("@personalDownload").then(({ request, response }) => {
			const json = typeof response.body === "string" ? response.body : JSON.stringify(response.body);
			expect(json).to.include("Desk assignment");
			expect(json).not.to.match(/omit D|Other subject/);
			cy.wrap(request.url).as("privateDownload");
		});
		cy.location("pathname").should("eq", page);
		login("other");
		cy.get("@privateDownload").then((url) => cy.request({ url, failOnStatusCode: false }).its("status").should("eq", 403));
	});

	it("keeps website downloads reachable with consent off and keeps the native form under its own setting", () => {
		login("subject");
		cy.visit("/request-data");
		cy.location("pathname").should("be.oneOf", ["/request-data", "/request-data/new"]);
		cy.visit("/me");
		cy.location("pathname").should("eq", "/privacy-consents");
		const decision = `button[data-policy="${fixture.profiles[0].policy}"]`;
		cy.get(decision).contains("Give consent").click();
		cy.get(decision).contains("Withdraw consent").click();
		cy.get(decision).contains("Give consent").should("be.visible");
		cy.task("infosecPrivacyFeatures", { controls: false, exports: true }, { timeout: 180000 });
		cy.visit("/me");
		cy.get('a[href="/personal-data-downloads"]').filter(":visible").first().click();
		cy.location("pathname").should("eq", "/personal-data-downloads");
		cy.request({ url: summary, failOnStatusCode: false }).its("status").should("eq", 403);
		cy.visit("/request-data");
		cy.location("pathname").should("be.oneOf", ["/request-data", "/request-data/new"]);
		cy.get("form.web-form").should("be.visible");
		const submission = { web_form: "request-data", data: JSON.stringify({ user: "unregistered@privacy-test.invalid" }) };
		cy.call(webForm, submission, { failOnStatusCode: false }).then((response) => {
			expect(response.status).to.eq(403);
			expect(response.body._server_messages).to.include("/personal-data-downloads");
		});
		cy.task("infosecPrivacyFeatures", { controls: false, exports: false }, { timeout: 180000 });
		cy.call(webForm, submission).its("status").should("eq", 200);
	});
});
