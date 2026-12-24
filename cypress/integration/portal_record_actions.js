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
		cy.contains(teamLeave + " button", "Annual Leave Schedule").click();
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

	it("opens and edits a planned period through the team calendar", () => {
		open("lead", "my-team");
		const record = {
			name: "synthetic-planned-period",
			plan_title: "Synthetic Planned Leave",
			employee: fixture.employee_doc,
			company: fixture.company,
			from_date: fixture.today,
			to_date: fixture.today,
			actions: ["write"],
		};
		reply("list_records", { create: true, records: [record] }).as("periods");
		reply("read_record", record).as("period");
		reply("save_record", record).as("edit");
		cy.contains(teamLeave + " button", "Planned Leave Calendar").click();
		cy.wait("@periods").its("request.body").should("include", "kind=leave");
		cy.contains(modal + " .fc-event", record.plan_title).click();
		cy.wait("@period");
		cy.get(modal).last().within(() => {
			cy.get('input[data-fieldname="company"]').should("have.value", fixture.company);
			cy.get('input[data-fieldname="plan_title"]').clear().type("Updated Synthetic Period");
			cy.contains(".modal-footer button", "Save").click();
		});
		cy.wait("@edit").its("request.body").should("include", "Updated");
		cy.wait("@periods");
		cy.get(modal + " .fc-view").should("be.visible");
		cy.get(modal + " .btn-modal-close").click();
	});

	it("opens the default leave application calendar from both timeline ranges", () => {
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
	});

	it("uses the saved calendar after reload and opens the default when cleared", () => {
		open("lead", "my-team");
		cy.then(() => calendarSetting(fixture.calendar_view));
		cy.reload();
		cy.then(() => openSchedule(fixture.calendar_view));
		cy.openDesk("/app/my-team");
		calendarSetting("");
		cy.reload();
		openSchedule();
	});

	it("opens the default calendar when the saved view is missing", () => {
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
