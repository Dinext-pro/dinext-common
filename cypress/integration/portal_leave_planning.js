const source = "Leave Application";
const request = "Request Leave Plan Approval";
const direct = "Request Unplanned Leave";
const approve = "Approve and Submit Leave";
const revise = "Return Leave for Revision";
const workflow = "frappe.model.workflow.";

describe("Leave decisions through Dinext Workflow", () => {
	let fixture;
	let name;

	before(() => cy.task("leavePlanningSeed", null, { log: false, timeout: 330000 }).then((value) => {
		fixture = value;
	}));
	after(() => { if (fixture) cy.task("portalCabinetCleanup", fixture.key, { timeout: 240000 }); });

	function login(role) {
		cy.login(fixture[role], fixture.password);
		cy.openDesk(role === "lead" ? "/app/my-team" : "/app/my-cabinet");
	}

	function date(offset) {
		const day = new Date(fixture.today + "T00:00:00Z");
		day.setUTCDate(day.getUTCDate() + offset);
		return day.toISOString().slice(0, 10);
	}

	function draft(offset) {
		const doc = {
			doctype: source, company: fixture.company, employee: fixture.employee_doc,
			leave_type: fixture.leave_type, leave_approver: fixture.lead,
			from_date: date(offset), to_date: date(offset), posting_date: fixture.today, status: "Open",
		};
		cy.call("frappe.client.insert", { doc }).its("body.message").then((saved) => {
			name = saved.name;
			expect(saved.docstatus).to.eq(0);
		});
	}

	function actions() {
		return cy.then(() => cy.call(workflow + "get_transitions", { doc: { doctype: source, name } }))
			.its("body.message").then((rows) => rows.map((row) => row.action));
	}

	function vote(action, comment = "", success = true) {
		return cy.then(() => cy.call(workflow + "apply_workflow", {
			doc: { doctype: source, name }, action, comment,
		}, { failOnStatusCode: success }));
	}

	function employeeFormAction(action) {
		cy.then(() => cy.openDesk("/app/leave-application/" + encodeURIComponent(name)));
		cy.window().its("cur_frm.doc.leave_approver").should("eq", fixture.lead);
		cy.intercept("POST", "**/api/method/frappe.model.workflow.apply_workflow").as("employeeVote");
		cy.get(".page-container:visible .actions-btn-group > button").click();
		cy.contains(".page-container:visible .dinext-workflow-transition", action).click();
		cy.wait("@employeeVote").its("response.statusCode").should("equal", 200);
		cy.get('.page-container:visible[aria-busy="true"], #freeze').should("not.exist");
	}

	function check(status, docstatus) {
		cy.then(() => cy.call("frappe.client.get", { doctype: source, name }))
			.its("body.message").should((doc) => {
				expect(doc.name).to.eq(name);
				if (status === "Cancelled") expect(doc.custom_leave_stage).to.eq("Leave Withdrawn");
				else expect(doc.status).to.eq(status);
				expect(doc.docstatus).to.eq(docstatus);
			});
	}

	it("Agree and confirm an annual plan", () => {
		login("employee");
		draft(30);
		actions().should("include.members", [request, direct]);
		employeeFormAction(request);
		login("lead");
		vote("Approve Leave Plan");
		check("Open", 0);
		actions().should("be.empty");
		login("employee");
		employeeFormAction("Confirm Leave Dates");
		cy.then(() => cy.call("frappe.client.get", { doctype: source, name }))
			.its("body.message.custom_leave_stage").should("eq", "Leave Pending Approval");
		login("lead");
		vote(approve);
		check("Approved", 1);
	});

	it("Revise and send directly", () => {
		login("employee");
		draft(24);
		vote(request);
		login("lead");
		vote(revise, "", false).its("status").should("be.gte", 400);
		vote(revise, "Please move the dates");
		login("employee");
		cy.then(() => cy.call("frappe.client.set_value", {
			doctype: source, name, fieldname: { from_date: date(12), to_date: date(12) },
		}));
		actions().should("not.include", request).and("include", "Request Final Approval");
		vote("Request Final Approval");
		cy.then(() => cy.call("frappe.client.get", { doctype: source, name }))
			.its("body.message.custom_leave_stage").should("eq", "Leave Pending Approval");
		login("lead");
		vote(approve);
		check("Approved", 1);
	});

	it("Withdraw a request", () => {
		login("employee");
		draft(13);
		actions().should("not.include", request).and("include", direct);
		vote(direct);
		vote("Withdraw Leave Request");
		check("Cancelled", 0);
		draft(13);
		vote("Withdraw Leave Request");
	});

	it("uses the visible Workflow State styles and labels for both the intervals and legend", () => {
		login("employee");
		draft(18);
		vote(request);
		login("lead");
		vote("Approve Leave Plan");
		login("employee");
		draft(9);
		vote(direct);
		login("lead");
		cy.get('[data-portal-chart="leave"] canvas').should("exist");
		cy.window().then((win) => {
			const root = win.document.documentElement;
			const previous = root.dataset.theme;
			for (const theme of ["light", "dark", "light"]) {
				cy.then(() => { root.dataset.theme = theme; });
				cy.window().should((win) => {
					const host = win.document.querySelector('[data-portal-chart="leave"]');
					const { series, legend } = win.echarts.getInstanceByDom(host).getOption();
					const labels = [];
					for (const state of ["Leave Plan Agreed", "Leave Pending Approval"]) {
						const entry = series.find((row) => row.data.some((item) => item.period.workflow_state === state));
						expect(entry, state).to.exist;
						const label = legend[0].formatter(entry.name);
						expect(label).to.eq(win.__(state));
						labels.push(label);
						const sample = win.document.createElement("span");
						const style = win.frappe.boot.workflow_state_styles[state];
						const shade = { Success: "green", Warning: "orange", Danger: "red",
							Primary: "blue", Info: "light-blue", Inverse: "darkgrey" }[style] || "gray";
						sample.style.backgroundColor = `var(--bg-${shade})`;
						sample.style.color = `var(--text-on-${shade})`;
						host.parentNode.appendChild(sample);
						const { backgroundColor, color } = win.getComputedStyle(sample);
						sample.remove();
						expect(entry.itemStyle.color).to.eq(backgroundColor);
						expect(entry.itemStyle.borderWidth).to.eq(theme === "light" ? 1 : 0);
						if (theme === "light") expect(entry.itemStyle.borderColor).to.eq(color);
					}
					expect(new Set(labels).size).to.eq(2);
				});
			}
			cy.then(() => { root.dataset.theme = previous; });
		});
	});

	it("Pending plan crosses the threshold", () => {
		login("employee");
		draft(14);
		vote(request);
		login("lead");
		actions().should("have.members", ["Approve Leave Plan", revise]);
		cy.task("leavePlanningAdvance", fixture.key, { timeout: 200000 });
		actions().should("have.members", [approve, revise]);
		vote("Approve Leave Plan", "", false).its("status").should("be.gte", 400);
		check("Open", 0);
		vote(approve);
		check("Approved", 1);
		actions().should("be.empty");
	});
});
