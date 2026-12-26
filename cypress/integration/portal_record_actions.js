const api = "/api/method/dinext_common.portal.staff_records.";
const dashboardApi = "dinext_common.dinext_dashboard.api.";
const leaveEvents = "/api/method/hrms.hr.doctype.leave_application.leave_application.get_events";
const calendarPath = "/app/leave-application/view/calendar/";
const training = '[data-portal-widget="cabinet-training"]';
const teamLeave = '[data-portal-widget="team-leave"]';
const modal = ".modal.show";

function reply(method, message) {
	return cy.intercept({ method: "POST", pathname: api + method }, { body: { message } });
}

describe("Records in standard Desk workspaces", () => {
	let fixture;

	before(() => cy.task("portalRecordsSeed", null, { log: false }).then((result) => { fixture = result; }));
	after(() => { if (fixture) cy.task("portalCabinetCleanup", fixture.key); });

	function open(role, workspace) {
		cy.login(fixture[role], fixture.password);
		cy.openDesk("/app/" + workspace);
	}

	function editWidget(id) {
		const group = "#page-Workspaces .inner-group-button:has(.dx-dashboard-menu)";
		cy.get(group + " button").click({ scrollBehavior: "center" });
		cy.contains(group + " .dropdown-menu.show .dropdown-item", "Customize for Me").click();
		const edit = `[data-widget-id="${id}"] .dx-controls [aria-label="Edit"]`;
		cy.get(edit).then(([$button]) => $button.scrollIntoView({ block: "center" }));
		cy.get(edit).should("be.visible").click({ scrollBehavior: false });
	}

	function saveWidget() {
		cy.contains(modal + " .modal-footer .btn-primary", "Apply").click({ scrollBehavior: "center" });
		cy.get(modal).should("not.exist");
		cy.contains(".dx-toolbar button", "Save").click({ scrollBehavior: "center" });
		cy.get(".dx-toolbar").should("not.exist");
	}

	function certificateSetting(visible) {
		editWidget("cabinet-training");
		cy.window().its("cur_dialog").should((dialog) => {
			expect(dialog.display).to.eq(true);
			expect(dialog.has_field("provider_show_certificates")).to.eq(true);
		});
		const field = modal + ' input[data-fieldname="provider_show_certificates"]';
		if (visible) cy.get(field).check();
		else cy.get(field).uncheck();
		saveWidget();
	}

	function calendarSetting(name) {
		editWidget("team-leave");
		cy.get(modal + ' input[data-fieldname="provider_calendar_view"]').should("be.visible");
		cy.window().its("cur_dialog").then((dialog) => dialog.set_value("provider_calendar_view", name));
		saveWidget();
	}

	function openSchedule(name = "default") {
		cy.get(teamLeave).should("not.contain.text", "Annual Leave Schedule");
		cy.contains(teamLeave + " button", "Planned Leave Calendar").click();
		cy.location("pathname").should("eq", calendarPath + encodeURIComponent(name));
		cy.get(".fc-view").should("be.visible");
		cy.noPermissionDialog();
	}

	it("stores both customer settings for certificates in the existing dashboard", () => {
		open("employee", "my-cabinet");
		const scroll = { offset: { top: -120, left: 0 } };
		cy.contains(training + " button", "Training Certificates").scrollIntoView(scroll).should("be.visible");
		certificateSetting(false);
		cy.get(training).scrollIntoView(scroll).should("be.visible").and("not.contain.text", "Training Certificates");
		cy.reload();
		cy.get(training).scrollIntoView(scroll).should("be.visible").and("not.contain.text", "Training Certificates");
		certificateSetting(true);
		cy.contains(training + " button", "Training Certificates").scrollIntoView(scroll).should("be.visible");
	});

	it("offers the protected PDF in the training widget and rejects an unavailable record", () => {
		open("employee", "my-cabinet");
		const record = {
			name: "synthetic-training-certificate",
			certificate_title: "Synthetic Certificate",
			certificate_file: true,
			issued_on: fixture.today,
		};
		reply("list_records", { create: false, records: [record] }).as("certificates");
		reply("read_record", { ...record, actions: [] }).as("certificate");
		cy.contains(training + " button", "Training Certificates").click();
		cy.wait("@certificates").its("request.body").should("include", "kind=certificate");
		cy.contains(modal + " button", record.certificate_title).click();
		cy.wait("@certificate");
		cy.contains(modal + " a", "Download PDF").should("have.attr", "href")
			.and("include", "download_certificate?name=" + record.name);
		cy.request({
			url: api + "download_certificate?name=unavailable-synthetic-record",
			failOnStatusCode: false,
		}).its("status").should("eq", 403);
		cy.location("pathname").should("eq", "/app/my-cabinet");
	});

	it("Personal balance and navigation", () => {
		open("employee", "my-cabinet");
		const personal = '[data-portal-widget="cabinet-balance"]';
		cy.contains(personal + " button", "Leave History").should("exist");
		editWidget("cabinet-balance");
		cy.window().its("cur_dialog").then(async (dialog) => {
			await dialog.set_value("provider_leave_types", [fixture.leave_type]);
			await dialog.set_value("provider_leave_states", ["Approved"]);
			await dialog.set_value("provider_year", fixture.year + 1);
		});
		saveWidget();
		cy.reload();
		cy.intercept({ method: "GET", pathname: leaveEvents }).as("personalCalendar");
		cy.contains(personal + " button", "Planned Leave Calendar").click();
		cy.wait("@personalCalendar").then(({ request, response }) => {
			expect(response.statusCode).to.eq(200);
			const filters = JSON.parse(request.query.filters);
			for (const [key, value] of [["employee", fixture.employee_doc], ["leave_type", fixture.leave_type], ["status", "Approved"]]) {
				expect(filters.find((row) => row[1] === key)[3]).to.include(value);
			}
		});
		cy.openDesk("/app/my-cabinet");
		cy.contains(personal + " button", "Leave Balances").click();
		cy.window().should((win) => {
			expect(win.frappe.query_report.report_name).to.eq("Employee Leave Balance Summary");
			expect(win.frappe.query_report.get_filter_values()).to.include({
				company: fixture.company, employee: fixture.employee_doc, date: (fixture.year + 1) + "-01-01",
			});
		});
		cy.noPermissionDialog();
	});

	it("Open the default leave application calendar", () => {
		cy.intercept({ method: "GET", pathname: leaveEvents }).as("leaveEvents");
		open("lead", "my-team");
		for (const [label, range] of [["Year", "year"], ["Four Weeks", "weeks"]]) {
			cy.contains(teamLeave + " button", label).click();
			cy.get(teamLeave + ` [data-portal-range="${range}"]`).should("exist");
			openSchedule();
			cy.wait("@leaveEvents").then(({ request, response }) => {
				expect(response.statusCode).to.eq(200);
				const employee = JSON.parse(request.query.filters).find((filter) => filter[1] === "employee");
				expect(employee[2]).to.eq("in");
				expect(employee[3]).to.include(fixture.employee_doc);
			});
			cy.contains(".fc-event", "Елена Морозова").click();
			cy.window().its("cur_frm.doc.employee").should("eq", fixture.employee_doc);
			cy.openDesk("/app/my-team");
		}
		cy.contains(teamLeave + " button", "Leave Balances").click();
		cy.window().should((win) => {
			expect(win.frappe.query_report.report_name).to.eq("Employee Leave Balance Summary");
			expect(win.frappe.query_report.get_filter_values().company).to.eq(fixture.company);
		});
		cy.noPermissionDialog();
	});

	it("Apply and clear a saved calendar", () => {
		open("lead", "my-team");
		cy.then(() => calendarSetting(fixture.calendar_view));
		cy.reload();
		cy.then(() => openSchedule(fixture.calendar_view));
		cy.openDesk("/app/my-team");
		calendarSetting("");
		cy.reload();
		openSchedule();
	});

	it("Open the calendar when a saved view is unavailable", () => {
		open("lead", "my-team");
		const workspace = "My Team";
		cy.call(dashboardApi + "get_dashboard", { workspace }).its("body.message").then(({ revision, widgets }) => {
			const row = widgets.find((widget) => widget.id === "team-leave");
			const options = { ...JSON.parse(row.options), calendar_view: "Unavailable Test Calendar" };
			cy.call(dashboardApi + "save_layout", {
				workspace,
				revision,
				patch: JSON.stringify({ "team-leave": { options: JSON.stringify(options) } }),
			});
		});
		cy.reload();
		openSchedule();
	});
});
