const nativeMode = [true, "true"].includes(Cypress.env("workflowNativeMode"));
const nativeActions = ".actions-btn-group:visible";

(nativeMode ? describe : describe.skip)("Native Workflow when the site opts out", () => {
	let fixture;

	before(() => {
		cy.task("workflowNativeSeed", null, { timeout: 310000 }).then((data) => { fixture = data; });
	});
	after(() => {
		cy.task("workflowScenariosCleanup", null, { timeout: 310000 });
	});

	it("describes how active workflow scenarios are selected", () => {
		cy.login(fixture.user, fixture.password);
		cy.openDesk("/app/workflow/" + encodeURIComponent(fixture.workflow));
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.name).to.equal(fixture.workflow);
			expect(win.frappe.boot.enable_parallel_workflow_approval).to.equal(false);
		});
		cy.contains('[data-fieldname="is_active"] .help-box',
			"Active workflows are selected by their activation conditions and selection order.")
			.should("be.visible").then(([$hint]) => {
				$hint.scrollIntoView({ block: "center", behavior: "instant" });
			});
		cy.noPermissionDialog();
		cy.screenshot("workflow-active-scenario-selection-help", { capture: "viewport" });
	});

	it("uses native list actions, Workflow Help and transition validation", () => {
		cy.login(fixture.user, fixture.password);
		cy.intercept("POST", "**/api/method/dinext_common.workflow_approval.api.get_common_list_transitions")
			.as("parallelMenu");
		cy.openDesk("/app/cypress-ordinary-source");
		cy.window().its("frappe.boot.enable_parallel_workflow_approval").should("eq", false);
		cy.get(`.list-row-checkbox[data-name="${fixture.name}"]`).check({ force: true });
		cy.get(".page-container:visible .actions-btn-group button:visible").first().click();
		cy.contains(nativeActions + " .dropdown-item:visible", "Approve").should("be.visible");
		cy.get(".dinext-list-workflow-item:visible").should("not.exist");
		cy.get("@parallelMenu.all").should("have.length", 0);
		cy.screenshot("01-explicit-opt-out-native-list-actions");

		cy.openDesk(`/app/cypress-ordinary-source/${fixture.name}`);
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.native_workflow_state).to.equal(fixture.start);
			expect(win.frappe.dinext.getWorkflowContext(win.cur_frm.doc)).to.equal(undefined);
		});
		cy.get(nativeActions + " > button").first().click();
		cy.contains(nativeActions + " .dropdown-item:visible", "Approve").should("be.visible");
		cy.get(".dinext-workflow-actions:visible").should("not.exist");
		cy.screenshot("02-explicit-opt-out-native-form-actions");
		cy.contains(nativeActions + " .dropdown-item", "Help").click();
		cy.contains(".modal:visible .modal-title", fixture.workflow).should("be.visible");
		cy.get(".dinext-workflow-diagram-dialog:visible").should("not.exist");
		cy.screenshot("03-explicit-opt-out-native-workflow-help");
		cy.window().its("cur_dialog.display").should("eq", true);
		cy.get(".modal:visible .btn-modal-close").click();

		cy.intercept("POST", "**/api/method/frappe.model.workflow.apply_workflow").as("nativeVote");
		cy.get(nativeActions + " > button").first().click();
		cy.contains(nativeActions + " .dropdown-item:visible", "Approve").click();
		cy.wait("@nativeVote").then(({ request, response }) => {
			const body = typeof request.body === "string"
				? Object.fromEntries(new URLSearchParams(request.body)) : request.body;
			expect(body.action).to.equal("Approve");
			expect(body).not.to.have.property("process_id");
			expect(response.statusCode).to.equal(200);
			expect(response.body.message?.native_workflow_state).to.equal(fixture.end);
		});
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.native_workflow_state).to.equal(fixture.end);
		});
		cy.reload();
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.native_workflow_state).to.equal(fixture.end);
		});
		cy.screenshot("04-explicit-opt-out-native-transition-applied");

		const editedTitle = "Cypress native Workflow document edited after approval";
		cy.intercept("POST", "**/api/method/frappe.desk.form.save.savedocs").as("nativeEdit");
		cy.get('.page-container:visible [data-fieldname="title"] input:visible').clear().type(editedTitle).blur();
		cy.get(".page-head:visible .primary-action:visible").click();
		cy.wait("@nativeEdit").then(({ response }) => {
			expect(response.statusCode).to.equal(200);
			const saved = response.body.docs?.find(({ name }) => name === fixture.name);
			expect(saved?.title).to.equal(editedTitle);
			expect(saved?.native_workflow_state).to.equal(fixture.end);
		});
		cy.reload();
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.title).to.equal(editedTitle);
			expect(win.cur_frm?.doc?.native_workflow_state).to.equal(fixture.end);
		});
		cy.screenshot("05-explicit-opt-out-ordinary-save-keeps-state");
	});
});
