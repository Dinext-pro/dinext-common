const load = () => Cypress.env("waDesk");

function openFilteredList(route, doctype, name) {
	const query = new URLSearchParams([[doctype + ".name", name]]);
	cy.openDesk(route + "?" + query.toString());
	cy.window().its("cur_list.doctype").should("eq", doctype);
	return cy.get(".page-container:visible .list-row-container", { timeout: 60000 }).should("have.length", 1);
}

const workflowDocumentRequests = (calls, doctype) =>
	calls.filter((call) => {
		const body = call.request.body;
		const raw = typeof body === "string" ? body : JSON.stringify(body || {});
		return raw.includes(doctype) || raw.includes(encodeURIComponent(doctype));
	});

context("workflow action desk", () => {
	before(() => {
		cy.task("workflowActionDeskSeed", null, { timeout: 310000 })
			.then(data => Cypress.env("waDesk", data));
	});

	after(() => {
		cy.task("workflowActionDeskCleanup", null, { timeout: 310000 });
	});

	it("System Manager sees the list and the form", () => {
		const fixture = load();
		cy.login(fixture.manager, fixture.password);
		openFilteredList("/app/workflow-action", "Workflow Action", fixture.action).should("contain", fixture.issue);
		cy.screenshot("01-workflow-action-manager-list");
		cy.visit(`/app/workflow-action/${fixture.action}`);
		cy.get("[data-fieldname='status']", { timeout: 20000 }).should("be.visible");
		cy.location("pathname").should("include", "/workflow-action/");
		cy.screenshot("02-workflow-action-manager-form");
	});

	it("Another user sees an empty list", () => {
		const fixture = load();
		cy.login(fixture.approver, fixture.password);
		cy.intercept("POST", "/api/method/frappe.desk.reportview.get").as("reportview");
		cy.openDesk("/app/workflow-action");
		cy.get(".no-result", { timeout: 20000 }).should("be.visible");
		cy.get(".list-row-container").should("not.exist");
		cy.screenshot("03-workflow-action-approver-empty-list");
		cy.get("@reportview.all").then((calls) => {
			expect(workflowDocumentRequests(calls, "Workflow Action")).to.have.length(0);
		});
	});

	it("Another user opening the card lands on the source", () => {
		const fixture = load();
		cy.login(fixture.approver, fixture.password);
		cy.openDesk(`/app/workflow-action/${fixture.action}`);
		cy.location("pathname", { timeout: 20000 }).should("eq", `/app/issue/${fixture.issue}`);
		cy.get(".form-dashboard", { timeout: 20000 }).should("exist");
		cy.screenshot("07-workflow-action-source-redirect", { capture: "viewport" });
	});

	it("denies a linked Workflow Action when the source is no longer available", () => {
		const fixture = load();
		cy.login(fixture.approver, fixture.password);
		cy.request({
			url: "/api/resource/Workflow%20Action/" + encodeURIComponent(fixture.blank_action),
			failOnStatusCode: false,
		}).its("status").should("eq", 403);
	});

	it("System Manager sees the task list and form", () => {
		const fixture = load();
		cy.login(fixture.manager, fixture.password);
		openFilteredList("/app/workflow-task", "Workflow Task", fixture.task);
		cy.window({ timeout: 120000 }).should((win) => {
			expect(win.cur_list.data?.map(({ name }) => name)).to.deep.equal([fixture.task]);
		});
		cy.get(`.page-container:visible .list-row-container a[data-name="${fixture.task}"]`)
			.should("have.attr", "href").and("include", `/app/issue/${fixture.issue}`);
		cy.screenshot("04-workflow-task-manager-list");
		cy.visit(`/app/workflow-task/${fixture.task}`);
		cy.get("[data-fieldname='status']", { timeout: 20000 }).should("be.visible");
		cy.location("pathname").should("include", "/workflow-task/");
		cy.contains(":visible", "Open source document").should("be.visible");
		cy.screenshot("05-workflow-task-manager-form");
		["dark", "light"].forEach((theme) => {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("[data-fieldname='status']").should("be.visible");
		});
	});

	it("Another user sees an empty task list without requests", () => {
		const fixture = load();
		cy.login(fixture.approver, fixture.password);
		cy.intercept("POST", "/api/method/frappe.desk.reportview.get").as("taskRows");
		cy.intercept("POST", "/api/method/frappe.desk.reportview.get_count").as("taskCount");
		cy.openDesk("/app/workflow-task");
		cy.get(".no-result", { timeout: 20000 }).should("be.visible");
		cy.get(".list-row-container").should("not.exist");
		["dark", "light"].forEach((theme) => {
			cy.window().then((win) => {
				win.frappe.ui.set_theme(theme);
				return win.cur_list.refresh();
			});
			cy.get(".no-result").should("be.visible");
			cy.get(".list-row-container").should("not.exist");
		});
		cy.screenshot("06-workflow-task-approver-empty-list");
		cy.get("@taskRows.all").then((calls) => {
			expect(workflowDocumentRequests(calls, "Workflow Task")).to.have.length(0);
		});
		cy.get("@taskCount.all").then((calls) => {
			expect(workflowDocumentRequests(calls, "Workflow Task")).to.have.length(0);
		});
	});

	it("Another user opening a task lands on the source", () => {
		const fixture = load();
		cy.login(fixture.approver, fixture.password);
		cy.openDesk(`/app/workflow-task/${fixture.task}`);
		cy.location("pathname", { timeout: 20000 }).should("eq", `/app/issue/${fixture.issue}`);
		cy.get(".form-dashboard", { timeout: 20000 }).should("exist");
		cy.screenshot("08-workflow-task-source-redirect", { capture: "viewport" });
	});

	it("Task without a live source does not show fields", () => {
		const fixture = load();
		cy.login(fixture.approver, fixture.password);
		[fixture.deleted_task, fixture.missing_task].forEach((task) => {
			cy.openDesk(`/app/workflow-task/${task}`);
			cy.location("pathname", { timeout: 20000 }).should(
				"include",
				`/workflow-task/${task}`
			);
			["dark", "light"].forEach((theme) => {
				cy.window().then((win) => win.frappe.ui.set_theme(theme));
				cy.get("[data-fieldname='status']").should("not.be.visible");
				cy.get(".custom-actions:visible button").should("not.exist");
			});
		});
		cy.screenshot("09-workflow-task-unavailable-source", { capture: "viewport" });
	});
});
