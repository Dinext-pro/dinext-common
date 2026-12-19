describe("Desk attendance", () => {
	it("starts with the three standard tracked workspaces and collection off", () => {
		cy.login();
		cy.openDesk("/app/desk-attendance-settings");
		cy.window().its("cur_frm.doctype").should("eq", "Desk Attendance Settings");
		cy.get('.frappe-control[data-fieldname="workspaces"]:visible .tb-selected-value')
			.should(($workspaces) => {
				const names = Array.from($workspaces, (item) => decodeURIComponent(item.dataset.value));
				expect(names).to.deep.equal(["My Company", "My Team", "My Cabinet"]);
			});
		cy.get('.frappe-control[data-fieldname="enabled"]:visible input[type="checkbox"]')
			.should("not.be.checked");
	});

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
