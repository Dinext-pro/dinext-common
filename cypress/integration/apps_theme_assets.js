describe("App launcher Website Theme", () => {
	it("loads the active stylesheet and renders the app names with local Inter", () => {
		cy.login();
		cy.intercept("GET", "**/files/website_theme/*.css*").as("theme");
		cy.intercept("GET", "**/assets/frappe/css/fonts/inter/inter.css*").as("interStylesheet");
		cy.intercept("GET", "**/assets/frappe/css/fonts/inter/*.woff2*").as("interFont");
		cy.visit("/apps");

		cy.wait("@theme").its("response.statusCode").should("eq", 200);
		cy.wait("@interStylesheet").its("response.statusCode").should("eq", 200);
		cy.wait("@interFont").its("response.statusCode").should("eq", 200);
		cy.get(".apps").should("have.css", "display", "grid");
		cy.get(".apps .app-title").first().should(($title) => {
			const primaryFont = $title.css("font-family").split(",")[0].replace(/["']/g, "").trim();
			expect(primaryFont).to.be.oneOf(["InterVariable", "Inter"]);
		});
		cy.document().then((doc) => doc.fonts.ready).then((faces) => {
			const interLoaded = Array.from(faces).some(({ family, status }) =>
				/Inter(?:Variable)?/.test(family) && status === "loaded"
			);
			expect(interLoaded, "the browser loaded an Inter font face").to.eq(true);
		});
	});
});
