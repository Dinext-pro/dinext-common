describe("Privacy consent in the personal account", () => {
	const center = "/privacy-consents";
	const decide = "dinext_common.infosec.privacy_consent.set_decision";
	let fixture;

	beforeEach(() => {
		cy.task("infosecPrivacySeed", null, {timeout: 180000}).then((data) => { fixture = data; });
	});
	afterEach(() => cy.task("infosecPrivacyCleanup", null, {timeout: 180000}));

	function openSession(label) {
		const user = fixture.users.subject;
		cy.session([user, label], () => {
			cy.request({
				method: "POST", url: "/api/method/login", body: {usr: user, pwd: fixture.password}, log: false,
			});
		}, {
			cacheAcrossSpecs: false,
			validate() {
				cy.request("/api/method/frappe.auth.get_logged_user").its("body.message").should("equal", user);
			},
		});
	}

	function button(profile, action) {
		return cy.get(`button[data-policy="${profile.policy}"][data-version="${profile.version}"][data-action="${action}"]`);
	}

	function protectedRequest(profile, status) {
		cy.request({url: profile.path, failOnStatusCode: false, followRedirect: false}).then((response) => {
			expect(response.status).to.equal(status);
			expect(response.headers["cache-control"]).to.contain("no-store");
		});
	}

	it("shows the current terms on the first visit and grants each protected operation separately", () => {
		const [website, document] = fixture.profiles;
		openSession("first visit");
		cy.visit(website.path);
		cy.location("pathname").should("equal", center);
		button(website, "accept").should("be.visible");
		button(document, "accept").should("be.visible");
		protectedRequest(website, 403);
		protectedRequest(document, 403);
		button(website, "accept").click();
		button(website, "withdraw").should("be.visible");
		protectedRequest(website, 200);
		protectedRequest(document, 403);
		cy.visit(website.path);
		cy.get(`a[href="${center}"]`).filter(":visible").first().click();
		button(document, "accept").click();
		button(document, "withdraw").should("be.visible");
		protectedRequest(document, 200);
	});

	it("applies withdrawal to both existing sessions and still accepts the subject's export request", () => {
		const [website] = fixture.profiles;
		openSession("session A");
		cy.getCookie("sid", {log: false}).then((cookie) => cy.wrap(cookie.value, {log: false}).as("sessionA"));
		openSession("session B");
		cy.get("@sessionA", {log: false}).then((first) => {
			cy.getCookie("sid", {log: false}).then((cookie) => {
				expect(cookie.value !== first, "two independent authenticated sessions").to.equal(true);
			});
		});
		cy.visit(center);
		button(website, "accept").click();
		button(website, "withdraw").should("be.visible");
		openSession("session A");
		cy.visit(center);
		protectedRequest(website, 200);
		button(website, "withdraw").click();
		button(website, "accept").should("be.visible");
		protectedRequest(website, 403);
		openSession("session B");
		cy.visit(center);
		protectedRequest(website, 403);
		cy.call(decide, {
			policy: website.policy, version: website.version, action: "accept", expected_revision: 0,
		}, {failOnStatusCode: false}).its("status").should("be.oneOf", [409, 417]);
		protectedRequest(website, 403);
		cy.get('a[href="/personal-data-downloads"]').click();
		cy.get("#request-personal-export").click();
		cy.get("table tbody tr").should("have.length.at.least", 1);
		cy.visit(center);
		button(website, "accept").click();
		button(website, "withdraw").should("be.visible");
		protectedRequest(website, 200);
	});
});
