function dismissKanbanNotice() {
	cy.window().then((win) => {
		const dialog = win.frappe.msg_dialog;
		if (dialog?.$wrapper?.is(":visible") && dialog.msg_area?.text().includes("Kanban Board")) {
			dialog.hide();
		}
	});
}

describe("Portal search and live Desk announcements", () => {
	let fixture;
	before(() => cy.task("portalDeskSeed").then((value) => { fixture = value; }));
	after(() => cy.task("portalDeskCleanup"));

	it("finds an unseen surname form in the header and the native report", () => {
		cy.login(fixture.reader, fixture.password);
		cy.visit("/app/note/" + encodeURIComponent(fixture.article));
		cy.get("#navbar-search").should("be.visible").focus().invoke("val", "Соловьёвой").trigger("input");
		cy.contains(".awesomplete li", fixture.staff).should("be.visible");
		cy.contains(".awesomplete li", fixture.private).should("not.exist");
		cy.contains(".awesomplete li", "Search the portal").click();
		cy.location("pathname").should("include", "/app/query-report/");
		cy.contains(".report-wrapper a", fixture.staff).should("be.visible");
		cy.contains(".report-wrapper", fixture.private).should("not.exist");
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
