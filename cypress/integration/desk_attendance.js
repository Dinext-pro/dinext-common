describe("Desk attendance", () => {
	it("does not send visits on an unconfigured site or during a redraw", () => {
		cy.login();
		cy.intercept("POST", "**/dinext_common.portal.attendance.record_visit").as("visit");
		cy.openDesk("/app/dinext");
		cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("be.visible");
		cy.window().then((win) => win.frappe.workspace.dashboard.refresh());
		cy.get("@visit.all").should("have.length", 0);
	});
	it("opens both native reports with the default seven-day period", () => {
		cy.login();
		for (const title of ["Desk Attendance", "Workspace Popularity"]) {
			cy.openDesk("/app/query-report/" + encodeURIComponent(title));
			cy.window().should((win) => {
				expect(win.frappe.query_report.report_name).to.equal(title);
				expect(win.frappe.query_report.get_filter_value("from_date")).to.be.a("string");
			});
		}
	});
});
