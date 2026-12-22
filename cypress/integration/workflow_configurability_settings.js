const selectors = {
	recheck: '.frappe-control[data-fieldname="custom_recheck_approver_eligibility"]',
	rowEdit: '[data-fieldname="transitions"] .grid-row[data-idx="1"] .btn-open-row',
	policy: '.grid-row-open [data-fieldname="custom_parallel_approval_policy"] select',
	state: '.grid-row-open [data-fieldname="state"] input',
	minimum: '.grid-row-open [data-fieldname="custom_minimum_approvals"] input',
	minimumPolicy: '.grid-row-open [data-fieldname="custom_minimum_policy"]',
	source: '.grid-row-open [data-fieldname="custom_approver_source"]',
	group: '.grid-row-open [data-fieldname="custom_approver_group"]',
	actions: ".actions-btn-group:visible",
};

const capture = (name, options = {}) => cy.screenshot(name, { capture: "viewport", ...options });

describe("Workflow settings in the standard Frappe form", { viewportWidth: 1280, viewportHeight: 720 }, () => {
	let fixture;
	const input = (selector) => cy.get(selector + ":visible");
	const recheck = selectors.recheck + " input[type='checkbox']";
	const workflowUrl = () => "/app/workflow/" + encodeURIComponent(fixture.workflows[0]);
	const sourceUrl = (name) => "/app/cypress-scenario-source/" + encodeURIComponent(name);

	function centerForScreenshot(selector) {
		input(selector).then(([$field]) => {
			$field.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
		});
		input(selector).should(([$field]) => {
			const viewport = $field.ownerDocument.documentElement;
			const { top, bottom, left } = $field.getBoundingClientRect();
			expect(top, "field is clear of the Desk header").to.be.greaterThan(70);
			expect(bottom, "field is inside the screenshot").to.be.lessThan(viewport.clientHeight);
			expect(left, "field label is inside the screenshot").to.be.within(0, viewport.clientWidth - 100);
		});
	}

	function openTransition() {
		input(selectors.rowEdit).scrollIntoView().click();
		input(selectors.policy).should("be.visible");
	}

	function openSettings() {
		cy.login(fixture.designer, fixture.password);
		cy.openDesk(workflowUrl());
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.name).to.equal(fixture.workflows[0]);
			expect(win.frappe.boot.lang).to.equal("ru");
			expect(win.frappe.boot.enable_parallel_workflow_approval).to.equal(true);
		});
		cy.window().its("frappe.request.ajax_count").should("eq", 0);
		cy.window().should((win) => {
			expect(win.cur_frm.doc.workflow_name, "editable Workflow name").to.eq(fixture.workflows[0]);
			expect(win.cur_frm.doc.custom_selection_order, "editable selection order").to.be.greaterThan(0);
		});
		cy.get(".modal:visible, .modal-backdrop.show:visible, #freeze:visible").should("not.exist");
	}

	function enableEligibilityRecheck() {
		input(recheck).then((checkbox) => {
			if (!checkbox.is(":checked")) {
				cy.get(selectors.recheck + " .label-area:visible").click({ scrollBehavior: "center" });
			}
		});
		input(recheck).should("be.checked");
	}

	function chooseGroupAndMinimum(minimum) {
		let initialState;
		cy.window().then((win) => {
			initialState = win.cur_frm.doc.transitions[0].state;
			expect(initialState).to.be.a("string").and.not.be.empty;
		});
		openTransition();
		input(selectors.state).should("be.focused");
		input(selectors.policy).select("Minimum");
		input(selectors.minimum).clear();
		input(selectors.minimum).type(String(minimum)).blur();
		input(selectors.minimumPolicy + " select").select("Strict");
		input(selectors.source + " select").select("User Group");
		input(selectors.group + " input").clear();
		input(selectors.group + " input").type(fixture.group);
		cy.get(selectors.group + " .awesomplete [role='option']:visible")
			.contains(fixture.group).click();
		cy.window().should((win) => {
			const [row] = win.cur_frm.doc.transitions;
			expect(row.state).to.equal(initialState);
			expect(row.custom_minimum_approvals).to.equal(minimum);
			expect(row.custom_minimum_policy).to.equal("Strict");
			expect(row.custom_approver_source).to.equal("User Group");
			expect(row.custom_approver_group).to.equal(fixture.group);
		});
	}

	function saveSettings() {
		cy.intercept("POST", "**/api/method/frappe.workflow.doctype.workflow.workflow.get_workflow_state_count")
			.as("checkWorkflowStates");
		cy.intercept("POST", "**/api/method/frappe.desk.form.save.savedocs").as("saveWorkflow");
		cy.window().then((win) => { win.cur_frm.save().catch(() => {}); });
		cy.wait("@checkWorkflowStates").then(({ response }) => {
			expect(response.statusCode, response.body?.exception || "Workflow state check status").to.equal(200);
			if (response.body.message?.length) {
				cy.get(".modal:visible").should("be.visible");
				capture("workflow-standard-save-confirmation-ru");
				cy.window().then((win) => {
					cy.contains(".modal:visible button.btn-primary", win.__("Save Anyway")).click();
				});
			}
		});
		cy.wait("@saveWorkflow", { requestTimeout: 20000 }).then(({ response }) => {
			expect(response.statusCode, response.body?.exception || "Workflow save status").to.equal(200);
			expect(response.body.docs?.some((doc) => doc.name === fixture.workflows[0])).to.equal(true);
		});
		cy.window().should((win) => expect(win.cur_frm.is_dirty()).to.equal(false));
		cy.get(".modal:visible").should("not.exist");
	}

	function insertSource(label) {
		return cy.task("workflowConfigurationSourceSeed", label, { timeout: 310000 }).its("name");
	}

	function openSourceAs(user, name) {
		cy.login(user, fixture.password);
		cy.openDesk(sourceUrl(name));
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.name).to.equal(name);
			expect(win.frappe.dinext.getWorkflowContext(win.cur_frm.doc)?.workflow).to.eq(fixture.workflows[0]);
		});
	}

	function showActions() {
		const selector = "button[data-toggle='dropdown']:visible";
		cy.scrollTo("top", { ensureScrollable: false });
		return cy.window()
			.should((win) => expect(win.cur_frm.page.actions_btn_group.find(selector)).to.have.length(1))
			.then((win) => {
				const [button] = win.cur_frm.page.actions_btn_group.find(selector);
				if (button.getAttribute("aria-expanded") !== "true") button.click();
			});
	}

	function currentActions(labels) {
		return cy.window().should((win) => {
			const buttons = win.$(selectors.actions).find(".dinext-workflow-transition").toArray();
			expect(buttons.map((button) => button.textContent.trim()))
				.to.have.members(labels.map((action) => win.__(action)));
		});
	}

	before(() => {
		cy.task("workflowConfigurationSeed", null, { timeout: 310000 }).then((data) => { fixture = data; });
	});
	after(() => {
		cy.task("workflowScenariosCleanup", null, { timeout: 310000 });
	});

	it("places the source fields after Allowed in every mode", () => {
		openSettings();
		openTransition();
		const sourceControls = ["custom_approver_field", "custom_approver_group", "custom_approver_provider"];
		const modes = [
			["Role", []],
			["User Field", ["custom_approver_field"]],
			["User Group", ["custom_approver_group"]],
			["Child Table", ["custom_approver_field"]],
			["Registered Source", ["custom_approver_provider"]],
		];
		for (const [mode, extraFields] of modes) {
			input(selectors.source + " select").select(mode);
			cy.get(".grid-row-open .grid-form-body .frappe-control[data-fieldname]:visible").should(($controls) => {
				const fieldnames = Array.from($controls, (control) => control.dataset.fieldname);
				const start = fieldnames.indexOf("allowed");
				const expected = ["allowed", "custom_approver_source", ...extraFields, "allow_self_approval"];
				expect(start, mode + " Allowed position").to.be.at.least(0);
				expect(fieldnames.slice(start, start + expected.length), mode + " field order").to.deep.equal(expected);
				expect(fieldnames.filter((name) => sourceControls.includes(name)), mode + " dependent fields")
					.to.deep.equal(extraFields);
			});
		}
	});

	it("saves a group and checks that eligible group members receive the configured action", () => {
		openSettings();
		cy.window().then((win) => win.frappe.ui.set_theme("light"));
		cy.document().its("documentElement").invoke("attr", "data-theme").should("eq", "light");
		input(recheck).should("not.be.checked");
		centerForScreenshot(recheck);
		capture("01-workflow-eligibility-default-ru");
		enableEligibilityRecheck();
		capture("02-workflow-eligibility-enabled-ru");

		chooseGroupAndMinimum(1);
		centerForScreenshot(selectors.minimumPolicy + " select");
		cy.get(selectors.minimumPolicy + " .control-label").should("contain", "согласующих");
		cy.get(selectors.source + " .control-label").should("contain", "согласующих");
		capture("03-workflow-transition-group-strict-minimum-light-ru");
		saveSettings();
		cy.reload();
		cy.window().should((win) => expect(win.cur_frm?.doc?.custom_recheck_approver_eligibility).to.eq(1));
		openTransition();
		input(selectors.minimumPolicy + " select").should("have.value", "Strict");
		input(selectors.group + " input").should("have.value", fixture.group);
		cy.window().then((win) => win.frappe.ui.set_theme("dark"));
		cy.document().its("documentElement").invoke("attr", "data-theme").should("eq", "dark");
		centerForScreenshot(selectors.minimumPolicy + " select");
		capture("04-workflow-transition-saved-dark-ru");

		cy.viewport(390, 844);
		cy.reload();
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.name).to.eq(fixture.workflows[0]);
			expect(win.cur_frm.fields_dict?.transitions?.grid?.grid_rows?.[0]?.toggle_view).to.be.a("function");
		});
		cy.window().then((win) => { win.cur_frm.fields_dict.transitions.grid.grid_rows[0].toggle_view(true); });
		input(selectors.minimumPolicy + " select").should("have.value", "Strict");
		input(selectors.group + " input").should("have.value", fixture.group);
		centerForScreenshot(selectors.source + " select");
		capture("05-workflow-transition-saved-mobile-ru");
		cy.viewport(1280, 720);

		insertSource("Group eligibility").then((name) => {
			openSourceAs(fixture.user, name);
			currentActions(["Approve", fixture.alternative]);
			showActions();
			capture("06-workflow-source-group-member-actions");

			openSourceAs(fixture.russian_user, name);
			currentActions([fixture.alternative]);
			showActions();
			capture("07-workflow-source-same-role-nonmember-actions");
		});
	});

	it("shows why a strict quorum is unreachable and keeps another action available", () => {
		openSettings();
		enableEligibilityRecheck();
		chooseGroupAndMinimum(2);
		saveSettings();
		insertSource("Strict quorum").then((name) => {
			openSourceAs(fixture.user, name);
			cy.contains(".dinext-workflow-round-errors", "Approve: 2 required, 1 available.").should("be.visible");
			capture("08-workflow-source-unreachable-minimum-diagnostic");
			currentActions([fixture.alternative]);
			showActions();
			capture("09-workflow-source-reachable-alternative");
		});
	});

	it("rejects a stored vote after group membership is revoked while another action stays available", () => {
		openSettings();
		enableEligibilityRecheck();
		chooseGroupAndMinimum(1);
		cy.window().then((win) => {
			if (win.cur_frm.is_dirty()) saveSettings();
		});
		insertSource("Eligibility changed").then((name) => {
			let previous;
			openSourceAs(fixture.user, name);
			currentActions(["Approve", fixture.alternative]);
			cy.window().then((win) => win.frappe.workflow.get_transitions(win.cur_frm.doc)).then((options) => {
				previous = options.find((row) => row.action === "Approve");
				expect(previous?.task_name).to.be.a("string");
			});
			showActions();
			capture("10-workflow-eligibility-before-revocation");

			cy.login();
			cy.openDesk();
			cy.call("frappe.client.get", { doctype: "User Group", name: fixture.group })
				.its("body.message").then((group) => {
					group.user_group_members = group.user_group_members.filter((member) => member.user !== fixture.user);
					return cy.call("frappe.client.save", { doc: JSON.stringify(group) });
				});

			cy.intercept("POST", "**/api/method/dinext_common.workflow_approval.api.get_form_approval_banner")
				.as("approvalSourceBanner");
			openSourceAs(fixture.user, name);
			cy.wait("@approvalSourceBanner").its("response.statusCode").should("eq", 200);
			cy.window().its("frappe.request.ajax_count").should("eq", 0);
			cy.get("#freeze:visible").should("not.exist");
			cy.window().then((win) => {
				expect(win.frappe.dinext.getWorkflowContext(win.cur_frm.doc).process_id).to.equal(previous.process_id);
				return cy.call("frappe.model.workflow.apply_workflow", {
					doc: JSON.stringify({ doctype: fixture.doctype, name }),
					action: previous.action,
					transition_uuid: previous.custom_transition_uuid,
					expected_transition_hash: previous.transition_semantic_hash,
					task_name: previous.task_name,
					workflow: previous.workflow,
					process_id: previous.process_id,
				}, { failOnStatusCode: false });
			}).its("status").should("eq", 403);
			cy.contains(".dinext-workflow-round-errors", "Approve: 1 required, 0 available.").should("be.visible");
			capture("11-workflow-eligibility-after-revocation", { disableTimersAndAnimations: false });
			currentActions([fixture.alternative]);
			const availableAction = () => cy.contains(selectors.actions + " .dropdown-item:visible", fixture.alternative)
				.should("be.visible");
			showActions();
			availableAction();
			capture("12-workflow-alternative-after-revocation", { disableTimersAndAnimations: false });
			cy.intercept("POST", "**/api/method/frappe.model.workflow.apply_workflow").as("applyAlternative");
			currentActions([fixture.alternative]);
			showActions();
			availableAction().then(([action]) => { action.click(); });
			cy.wait("@applyAlternative").its("response.statusCode").should("eq", 200);
			cy.window().its("cur_frm.doc").should((doc) => {
				expect(doc[fixture.state_fields[0]]).to.equal("Scenario Done A");
			});
			capture("13-workflow-alternative-completed-after-revocation");
		});
	});
});
