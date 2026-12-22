describe("My personal data in Desk and on the website", () => {
	const page = "/app/my-personal-data";
	const desk = "/app/user-profile";
	const dialog = '.modal.show:has([data-fieldname="policies"])';
	const summary = "/api/method/dinext_common.infosec.personal_data.get_summary";
	const reminder = "/api/method/dinext_common.infosec.personal_data.set_consent_reminder";
	const webForm = "frappe.website.doctype.web_form.web_form.accept";
	const requestMethod = "dinext_common.infosec.privacy_export.request_export";
	const downloadMethod = "dinext_common.infosec.privacy_export.download";
	const domain = new URL(Cypress.config("baseUrl")).hostname;
	let fixture;
	let deskVisit = 0;

	before(() => {
		cy.task("infosecPrivacySeed", null, { timeout: 180000 }).then((value) => {
			fixture = value;
		});
	});
	after(() => cy.task("infosecPrivacyCleanup", null, { timeout: 180000 }));

	beforeEach(() => {
		// The toolbar also loads calendar events for these minimal-role consent accounts.
		cy.intercept("**/api/method/frappe.desk.doctype.event.event.get_events*", { body: { message: [] } });
		cy.intercept({ method: "GET", pathname: summary, query: { reminder_only: "true" } }).as("deskNotice");
	});

	function login(role) {
		cy.clearCookies({ domain });
		cy.request({
			url: "/api/method/login",
			method: "POST",
			body: { usr: fixture.users[role], pwd: fixture.password },
			log: false,
		}).its("status", { log: false }).should("eq", 200);
	}

	function visitDesk(route = desk, notice = true) {
		if (notice) {
			cy.getCookie("dinext_consent_notice", { domain, log: false }).should("have.property", "value", "desk");
		}
		// Each sign-in should load its own Desk document and boot information.
		cy.visit(route, { qs: { privacy_visit: ++deskVisit } });
		cy.window().its("frappe.boot.dinext_privacy_consent_notice").should("eq", notice);
		if (notice) {
			cy.wait("@deskNotice").then(({ response }) => {
				expect(response.statusCode).to.equal(200);
				expect(response.headers["cache-control"]).to.include("no-store");
				expect(response.body.message.consents).not.to.be.empty;
			});
		}
	}

	function policy(index) {
		return `${dialog} [data-consent-policy="${fixture.profiles[index].policy}"]`;
	}

	function closeConsents() {
		cy.get(dialog).find(".btn-modal-close").click();
		cy.get(dialog).should("not.exist");
	}

	function openPersonalData() {
		cy.get(".dropdown-navbar-user [data-toggle=dropdown]").click();
		cy.contains("#toolbar-user a", "My Personal Data").click();
		cy.location("pathname").should("eq", page);
	}

	it("opens one consent notice over the requested Desk route at sign-in", () => {
		login("desk");
		visitDesk();
		cy.location("pathname").should("eq", desk);
		cy.get(policy(0)).contains("Synthetic terms").should("be.visible");
		cy.get(policy(1)).contains("Synthetic terms").should("be.visible");
		closeConsents();
		cy.reload();
		cy.window().its("frappe.boot.dinext_privacy_consent_notice").should("eq", false);
		cy.get(dialog).should("not.exist");

		login("desk");
		visitDesk();
		cy.get(policy(0)).should("be.visible");
		closeConsents();
	});

	it("mutes one current version for one account and shows the subsequent publication", () => {
		login("desk");
		cy.intercept("POST", reminder).as("setReminder");
		visitDesk();
		cy.get(policy(0)).contains("label", "Don't remind me again").click();
		cy.wait("@setReminder").its("response.body.message.reminder_suppressed").should("eq", true);
		cy.get(policy(0)).should("not.exist");
		cy.get(policy(1)).should("be.visible");
		cy.request({ url: fixture.profiles[0].path, failOnStatusCode: false }).its("status").should("eq", 403);

		login("desk_peer");
		visitDesk();
		cy.get(policy(0)).contains("label", "Больше не напоминать").should("be.visible");
		cy.get(policy(0)).find("input[type=checkbox]").should("not.be.checked");
		cy.get(policy(1)).should("not.exist");

		login("desk");
		visitDesk();
		cy.get(policy(1)).should("be.visible");
		cy.get(policy(0)).should("not.exist");
		closeConsents();
		openPersonalData();
		cy.contains("button", "Manage consents").click();
		cy.get(policy(0)).find("input[type=checkbox]").should("be.checked");
		cy.get(policy(0)).contains("label", "Don't remind me again").click();
		cy.wait("@setReminder").its("response.body.message.reminder_suppressed").should("eq", false);
		cy.get(policy(0)).find("input[type=checkbox]").should("not.be.checked");
		cy.get(policy(0)).contains("label", "Don't remind me again").click();
		cy.wait("@setReminder").its("response.body.message.reminder_suppressed").should("eq", true);
		cy.task("infosecPrivacyReviseConsent", fixture.profiles[0].policy);

		login("desk");
		visitDesk();
		cy.get(policy(0)).contains("Revised terms").should("be.visible");
		cy.get(policy(0)).find("input[type=checkbox]").should("not.be.checked");
		closeConsents();
	});

	it("opens the complete consent dialog through the configured Desk menu", () => {
		login("desk");
		cy.request({ url: summary, qs: { reminder_only: true } })
			.its("body.message.privacy_controls").should("eq", true);
		visitDesk(desk, false);
		cy.window().its("frappe.boot.navbar_settings.settings_dropdown").should((items) => {
			expect(items.filter((item) => item.route === page)).to.have.length(1);
		});
		openPersonalData();
		cy.contains("button", "Manage consents").click();
		cy.get(policy(0)).contains("button", "Give consent").should("be.visible");
		for (const theme of ["dark", "light"]) {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
			cy.get(policy(0)).contains("button", "Give consent").should("be.visible");
		}
		closeConsents();
	});

	it("records decisions from the dialog and shows the exact terms in history", () => {
		login("desk");
		cy.intercept({ pathname: "/api/method/frappe.desk.desk_page.getpage" }, (request) => {
			request.on("response", (response) => response.setDelay(2000));
		}).as("initialDeskPage");
		cy.intercept("GET", "/api/method/dinext_common.infosec.personal_data.get_consent_history*").as("consentHistory");
		visitDesk(page);
		cy.wait("@initialDeskPage").its("response.statusCode").should("eq", 200);
		cy.get(dialog).should("be.visible");
		closeConsents();
		cy.wait("@consentHistory").its("response.headers.cache-control").should("include", "no-store");
		cy.contains("button", "Manage consents").click();
		cy.get(policy(0)).contains("button", "Give consent").click();
		cy.get(policy(0)).contains("Consent given");
		cy.get(policy(0)).contains("button", "Withdraw consent").click();
		cy.get(policy(0)).contains("Consent withdrawn");
		closeConsents();
		const history = "[data-personal-data-history]";
		cy.get(history).contains("Consent given");
		cy.get(history).contains("Consent withdrawn");
		cy.get(history).contains("button", "View terms").first().click();
		cy.contains(".modal.show", "Synthetic terms").should("be.visible");
		cy.window().its("cur_dialog.display").should("eq", true);
		cy.get(".modal.show .btn-modal-close").click();
		cy.get(".modal.show").should("not.exist");
	});

	it("opens the Desk self-service page for a deliberate visit to the website shortcut", () => {
		login("desk");
		cy.visit("/privacy-consents");
		cy.location("pathname").should("eq", page);
	});

	it("creates and downloads only the current subject's managed data inside Desk", () => {
		login("desk");
		visitDesk(page);
		cy.get(dialog).should("be.visible");
		closeConsents();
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
