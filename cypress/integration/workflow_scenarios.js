const fixture = () => Cypress.env("workflowScenarios");
const contextMethod = "dinext_common.workflow_approval.scenarios.api.get_workflow_context";
const helper = "dinext_common.tests.workflow_scenario_ui";
const diagramApi = "/api/method/dinext_common.workflow_approval.diagram";
const monitoringHint = "You need permission to monitor this Workflow to select a status and view tasks and history.";

const movePointerTo = ([element]) => {
	const view = element.ownerDocument.defaultView;
	const frame = view.frameElement || view.parent.document.querySelector("iframe.aut-iframe");
	const viewport = frame.getBoundingClientRect();
	const bounds = element.getBoundingClientRect();
	const { x, y } = element instanceof view.SVGGeometryElement
		? element.getPointAtLength(element.getTotalLength() / 2).matrixTransform(element.getScreenCTM())
		: { x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2 };
	const scale = viewport.width / frame.offsetWidth;
	return Cypress.automation("remote:debugger:protocol", {
		command: "Input.dispatchMouseEvent",
		params: {
			type: "mouseMoved", pointerType: "mouse",
			x: viewport.left + x * scale,
			y: viewport.top + y * scale,
		},
	});
};

const openSource = (name) => {
	cy.window().then(win => win.frappe.set_route("Form", fixture().doctype, name));
	cy.window().should(win => {
		expect(win.cur_frm?.doc?.name).to.equal(name);
		expect(win.frappe.get_route().slice(2).join("/")).to.equal(name);
	});
};

const diagramDialog = ".dinext-workflow-diagram-dialog:visible";
const edgeTooltip = `${diagramDialog} .dinext-diagram-edge-tooltip`;
const arrow = (from, to) => `${diagramDialog} .dinext-diagram-edge-target[data-from="${from}"][data-to="${to}"]`;

const openDiagramFromActions = (name, help) => {
	const actions = ".actions-btn-group:visible";
	cy.openDesk(`/app/cypress-scenario-source/${name}`);
	cy.get(`${actions} > button`).first().click();
	cy.contains(`${actions} .dropdown-item`, help).click();
	cy.get(diagramDialog).should(([$dialog]) => {
		expect($dialog.getAnimations({ subtree: true }).some(animation => animation.playState === "running"))
			.to.equal(false);
	});
};

const hoverArrow = (selector) => {
	cy.get(selector).should("have.css", "display", "block");
	cy.get(selector).then(movePointerTo);
};

const seedWorkflows = () => cy.task("workflowScenariosSeed", null, { timeout: 310000 })
	.then(data => Cypress.env("workflowScenarios", data));
const cleanupWorkflows = () => cy.task("workflowScenariosCleanup", null, { timeout: 310000 });

context("multiple active workflow scenarios", () => {
	before(() => {
		seedWorkflows();
		cy.task("workflowOrdinarySourceSeed", null, { timeout: 310000 })
			.then(data => Cypress.env("workflowOrdinarySource", data));
	});
	after(cleanupWorkflows);
	beforeEach(() => {
		cy.login(fixture().user, fixture().password);
		cy.openDesk(`/app/cypress-scenario-source/${fixture().documents.a_form}`);
		cy.window().should(win => expect(win.cur_frm?.doc?.name).to.equal(fixture().documents.a_form));
	});

	it("keeps the ordinary document form and list on native Frappe Actions", () => {
		const { name, doctype } = Cypress.env("workflowOrdinarySource");
		cy.intercept("POST", "**/api/method/dinext_common.workflow_approval.api.get_common_list_transitions")
			.as("ordinaryWorkflowActions");
		cy.window().then(win => win.frappe.set_route("Form", doctype, name));
		cy.window().should(win => {
			expect(win.cur_frm?.doc?.name).to.equal(name);
			expect(win.frappe.dinext.getWorkflowContext(win.cur_frm.doc)).to.equal(undefined);
		});
		cy.get('.page-container:visible [data-fieldname="title"] input:visible').type(" edited");
		cy.get(".page-head:visible .primary-action:visible").should("be.visible");
		cy.get(".dinext-workflow-actions:visible").should("not.exist");
		cy.screenshot("01-native-document-form");

		cy.window().then(win => win.frappe.set_route("List", doctype, "List"));
		cy.window().its("cur_list.doctype").should("eq", doctype);
		cy.get(`.list-row-checkbox[data-name="${name}"]`).check({ force: true });
		cy.get(".page-container:visible .actions-btn-group button:visible").first().click();
		cy.contains(".actions-btn-group:visible .dropdown-item:visible", "Delete").should("be.visible");
		cy.get(".dinext-list-workflow-item:visible, .dinext-workflow-menu-status:visible").should("not.exist");
		cy.get("@ordinaryWorkflowActions.all").should("have.length", 0);
		cy.screenshot("02-native-document-list");
	});

	it("opens Workflow Help in overview mode for a reader without monitoring permission", () => {
		const data = fixture();
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		cy.login(data.diagram_reader, data.password);
		cy.openDesk(`/app/cypress-scenario-source/${data.documents.a_form}`);
		cy.window().should(win => expect(win.cur_frm?.doc?.name).to.equal(data.documents.a_form));
		cy.window().then(win => win.frappe.workflow.get_transitions(win.cur_frm.doc)).should("deep.equal", []);
		cy.intercept("GET", `**${diagramApi}.get_workflow_diagram*`).as("readerDiagram");
		cy.get(".actions-btn-group:visible > button").first().click();
		cy.contains(".actions-btn-group:visible .dropdown-item", /Help|Помощь/).click();
		cy.get(dialog).should("be.visible").within(() => {
			cy.get(".dinext-diagram-edge").should("have.length", 1);
			cy.get(".dinext-diagram-settings").should("not.exist");
			cy.get(".dinext-diagram-node[role='img'][data-current='true']").should("contain", "Scenario Waiting A").click();
			cy.get("button.dinext-diagram-node, .dinext-diagram-node[aria-pressed], .dinext-diagram-details")
				.should("not.exist");
			cy.contains(".dinext-diagram-notice", monitoringHint).should("be.visible")
				.and("have.css", "justify-content", "center").and("have.css", "text-align", "center");
		});
		for (const theme of ["dark", "light"]) {
			cy.window().then(win => win.frappe.ui.set_theme(theme));
			cy.document().its("documentElement").should("have.attr", "data-theme", theme);
			cy.contains(dialog + " .dinext-diagram-notice", monitoringHint).should(([notice]) => {
				const { defaultView: view } = notice.ownerDocument;
				const style = view.getComputedStyle(notice);
				const legend = view.getComputedStyle(notice.previousElementSibling);
				expect(style.fontSize, "monitoring hint text size").to.equal("12px");
				expect(style.color, "monitoring hint color relative to the legend").to.not.equal(legend.color);
			});
		}
		cy.screenshot("03-workflow-reader-overview");
		cy.wait("@readerDiagram").then(({ response }) => {
			const [route] = response.body.message.routes;
			expect(route.can_monitor).to.equal(false);
			return cy.request({
				url: `${diagramApi}.get_workflow_state_details`, failOnStatusCode: false,
				qs: { doctype: data.doctype, name: data.documents.a_form, route_key: route.key, state: "Scenario Waiting A" },
			});
		}).its("status").should("equal", 403);
		cy.get(dialog).should(modal => {
			const animations = modal[0].getAnimations({ subtree: true });
			expect(animations.some(animation => animation.playState === "running")).to.equal(false);
		});
		const ring = `${dialog} .dinext-diagram-node[data-current='true'] .dinext-diagram-ring`;
		cy.get(ring).then(movePointerTo);
		cy.get(ring).should(([$ring]) => expect($ring.matches(":hover")).to.equal(true))
			.and("have.css", "box-shadow", "none");
		cy.get(dialog).find(".btn-modal-close").click();
		cy.get(dialog).should("not.exist");
		cy.window().then(win => win.cur_frm.dirty());
		cy.window().should(win => expect(win.cur_frm.page.btn_primary.is(":visible")).to.equal(true));
	});

	it("links the pinned Workflow settings for an authorized user", () => {
		const data = fixture();
		cy.login();
		cy.openDesk(`/app/cypress-scenario-source/${data.documents.a_form}`);
		cy.get(".actions-btn-group:visible > button").first().click();
		cy.contains(".actions-btn-group:visible .dropdown-item", /Help|Помощь/).click();
		cy.get(".dinext-workflow-diagram-dialog:visible .dinext-diagram-settings").should("contain", data.workflows[0]);
		cy.get(".dinext-workflow-diagram-dialog:visible button.dinext-diagram-node").should("have.length", 2);
		cy.contains(".dinext-workflow-diagram-dialog:visible .dinext-diagram-notice", monitoringHint).should("not.exist");
		cy.get(".dinext-workflow-diagram-dialog:visible .dinext-diagram-settings").then(link => {
			expect(decodeURIComponent(link[0].pathname)).to.equal(`/app/workflow/${data.workflows[0]}`);
		});
		cy.screenshot("04-workflow-monitor-settings-link");
	});

	it("opens the same diagram from the expected-action widget", () => {
		cy.get(".dinext-pending-approvers .dinext-workflow-help").should("be.visible").should(button => {
			const label = button[0].ownerDocument.defaultView.__("Action expected from: {0}", [""]).trim();
			expect(button[0].nextSibling?.textContent?.trim()).to.contain(label);
		}).click();
		cy.get(".dinext-workflow-diagram-dialog:visible .dinext-diagram-node")
			.should("have.length", 2).first().should("have.attr", "data-current", "true");
	});

	it("fits the first three status circles on a phone and scrolls to the fourth", () => {
		const scroll = ".dinext-workflow-diagram-dialog:visible .dinext-diagram-scroll";
		const longStatus = "Waiting for the project director to approve the final completion report";
		const fourth = "Scenario Published";
		cy.viewport(360, 800);
		cy.intercept("GET", `**${diagramApi}.get_workflow_diagram*`, request => {
			request.continue(response => {
				const [route] = response.body.message.routes;
				let previous = route.nodes.at(-1);
				for (const state of [longStatus, fourth]) {
					const next = { ...previous, state, column: previous.column + 1, current: false, visited: false };
					route.nodes.push(next);
					route.edges.push({ from: previous.state, to: state, indirect: false });
					previous = next;
				}
			});
		}).as("longDiagram");
		cy.get(".dinext-pending-approvers .dinext-workflow-help").should("be.visible").click();
		cy.wait("@longDiagram");

		for (const width of [360, 320, 390]) {
			cy.viewport(width, 800);
			cy.get(scroll).should(([region]) => {
				const viewport = region.getBoundingClientRect();
				const rings = [...region.querySelectorAll(".dinext-diagram-ring")];
				expect(rings).to.have.length(4);
				const visible = rings.filter(ring => {
					const bounds = ring.getBoundingClientRect();
					return bounds.left >= viewport.left && bounds.right <= viewport.right;
				});
				expect(visible.map(ring => rings.indexOf(ring)), `whole circles at ${width}px`).to.deep.equal([0, 1, 2]);
				const tops = new Set(visible.map(ring => ring.getBoundingClientRect().top));
				expect(tops.size, "one horizontal row").to.equal(1);
				const label = region.querySelector(`[data-state="${longStatus}"] .dinext-diagram-node-label`);
				const bounds = label.getBoundingClientRect();
				expect(label.textContent).to.equal(longStatus);
				expect(label.scrollHeight, `full label at ${width}px`).to.be.at.most(Math.ceil(bounds.height));
				expect(bounds.left).to.be.at.least(viewport.left);
				expect(bounds.right).to.be.at.most(viewport.right);
				expect(bounds.bottom).to.be.at.most(viewport.bottom);
			});
		}

		cy.get(scroll).scrollTo("right").should(([region]) => {
			const ring = region.querySelector(`[data-state="${fourth}"] .dinext-diagram-ring`);
			const viewport = region.getBoundingClientRect();
			const bounds = ring.getBoundingClientRect();
			expect(bounds.left).to.be.at.least(viewport.left);
			expect(bounds.right).to.be.at.most(viewport.right);
		});
	});

	it("appends older rounds once and keeps the selected state and current tasks", () => {
		const data = fixture();
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		const status = `${dialog} button.dinext-diagram-node[data-current='true']`;
		const details = `${dialog} .dinext-diagram-details`;
		const rounds = `${dialog} .dinext-diagram-round`;
		const table = `${details} .dinext-diagram-table`;
		const expectedVotes = Array.from({ length: 27 }, (_, index) => `Diagram history vote ${index + 1}`);
		const votes = ($comments) => [...$comments].map(comment => comment.textContent);
		const pastComments = `${table} .dinext-diagram-past-round .dinext-diagram-task-comment`;

		cy.login();
		cy.openDesk();
		cy.call(`${helper}.seed_diagram_history`, {}).its("body.message").then(({ name, current_comment }) => {
			cy.login(data.user, data.password);
			cy.openDesk(`/app/cypress-scenario-source/${name}`);
			cy.get(".actions-btn-group:visible > button").first().should("be.visible").click();
			cy.contains(".actions-btn-group:visible .dropdown-item", "Help").should("be.visible").click();
			cy.get(status).click().should("have.attr", "aria-pressed", "true");
			cy.get(table).should("have.length", 1);
			cy.get(`${rounds}[data-current='true']`).should("have.length", 1).and("contain", "Current round")
				.nextUntil(".dinext-diagram-round").should($tasks => {
					expect($tasks.get().map(task => task.dataset.status)).to.have.members(["Working", "Completed"]);
					expect($tasks.filter("[data-status='Working']").text()).to.contain("Scenario Reviewer");
					const cell = $tasks.filter("[data-status='Completed']").find(".dinext-diagram-task-status");
					expect(cell.text()).to.contain("Approve");
					expect(cell.find("[data-workflow-style='success'] svg use").attr("href")).to.equal("#icon-check");
					expect(cell.find(".dinext-diagram-task-comment").text()).to.equal(current_comment);
					expect(cell.find("b")).to.have.length(0);
				});
			cy.get(rounds).should("have.length", 25);
			cy.get(pastComments).should($comments => {
				expect(votes($comments)).to.deep.equal(expectedVotes.slice(0, 24));
			});
			cy.get(rounds).should(([$current, $past]) => {
				const view = $current.ownerDocument.defaultView;
				expect($past.classList.contains("dinext-diagram-past-round")).to.equal(true);
				expect(view.getComputedStyle($past).color).not.to.equal(view.getComputedStyle($current).color);
			});
			cy.contains(details + " button", "Show older rounds").click();
			cy.get(rounds).should("have.length", 28);
			cy.get(pastComments).should($comments => {
				expect(votes($comments)).to.deep.equal(expectedVotes);
			});
			cy.get(status).should("have.attr", "aria-pressed", "true");
			cy.get(`${rounds}[data-current='true']`).should("have.length", 1);
			cy.contains(details + " button", "Show older rounds").should("not.exist");
		});
	});

	it("shows rounded returns, distinct outlines, and the approval deadline colors", () => {
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		const current = ".dinext-diagram-node[data-current='true']";
		const diagramMethod = "dinext_common.workflow_approval.diagram.get_workflow_diagram";
		cy.intercept("GET", `**/api/method/${diagramMethod}*`, request => {
			request.continue(response => {
				const [route] = response.body.message.routes;
				const active = route.nodes.find(node => node.current);
				const next = route.nodes.find(node => !node.current);
				active.segments = { on_time: 1, completed: 1, late: 1, overdue: 1, waiting: 0 };
				route.edges.push({ from: next.state, to: active.state, indirect: false });
			});
		}).as("diagramAppearance");
		cy.get(".dinext-pending-approvers .dinext-workflow-help").should("be.visible").click();
		cy.wait("@diagramAppearance");

		cy.get(dialog).within(() => {
			cy.get(".dinext-diagram-edge-return").should("have.attr", "d").and("match", /\bQ\b/);
			cy.get(".dinext-diagram-edges marker path").should("have.css", "stroke-linejoin", "round");
			cy.get(".dinext-diagram-current").should("not.exist");
			cy.get(current).find(".dinext-diagram-ring").should("have.css", "outline-style", "solid");

			cy.get(current).click().should("have.attr", "aria-pressed", "true");
			cy.get(".dinext-diagram-details").should("contain", "Scenario Reviewer").and("have.css", "text-align", "center");
			cy.get(".dinext-diagram-round").should("have.length", 1);
			cy.get(".dinext-diagram-round-title").should("have.css", "text-align", "center");
			cy.get(".dinext-diagram-table th").first().should("have.css", "text-align", "center");
			cy.get(".dinext-diagram-table td").first().should("have.css", "text-align", "center");
			cy.get(current).find(".dinext-diagram-ring").then(movePointerTo);
			cy.get(current).find(".dinext-diagram-ring").should(rings => {
				const ring = rings[0];
				const view = ring.ownerDocument.defaultView;
				expect(ring.matches(":hover")).to.equal(true);
				expect(view.getComputedStyle(ring).boxShadow).to.match(/0px 0px 0px 2px$/);
				expect(view.getComputedStyle(ring).outlineStyle).to.equal("solid");
				for (const outline of ["::before", "::after"]) {
					expect(view.getComputedStyle(ring, outline).borderTopStyle).to.equal("dashed");
				}
				expect(ring.style.backgroundImage).to.include("var(--diagram-completed) 0% 50%");
				expect(ring.style.backgroundImage).to.include("var(--diagram-late) 50% 75%");
				expect(ring.style.backgroundImage).to.include("var(--diagram-overdue) 75% 100%");
			});
			cy.get(".modal-header").then(movePointerTo);
			cy.get(current).find(".dinext-diagram-ring").should("have.css", "box-shadow", "none");
			for (const [segment, color] of [
				["completed", "rgb(2, 137, 247)"], ["late", "rgb(104, 70, 227)"], ["overdue", "rgb(224, 54, 54)"],
			]) {
				cy.get(`.dinext-diagram-legend [data-segment='${segment}']`).should(items => {
					const item = items[0];
					expect(item.ownerDocument.defaultView.getComputedStyle(item, "::before").backgroundColor).to.equal(color);
				});
			}
			cy.get(".dinext-diagram-node[data-current='false']").click().should("have.attr", "aria-pressed", "true");
			cy.get(current).should("have.attr", "aria-pressed", "false");
			cy.get(current).click().should("have.attr", "aria-pressed", "true");
			cy.get(".dinext-diagram-details").should("contain", "Scenario Reviewer");
			cy.screenshot("05-workflow-monitor-state-and-tasks");
		});
	});

	it("places a converging approval after the escalation and marks the true return", () => {
		const data = fixture();
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		cy.login();
		cy.openDesk();
		cy.call(`${helper}.seed_converging_diagram`, {}).its("body.message").then(route => {
			cy.login(data.user, data.password);
			cy.openDesk(`/app/cypress-scenario-source/${route.name}`);
			cy.get(".dinext-pending-approvers .dinext-workflow-help").should("be.visible").click();
			cy.get(dialog).should(([$diagram]) => {
				const ringLeft = state => $diagram.querySelector(`[data-state="${state}"] .dinext-diagram-ring`)
					.getBoundingClientRect().left;
				expect(ringLeft(route.approved)).to.be.greaterThan(ringLeft(route.escalation));
				expect(ringLeft(route.escalation)).to.equal(ringLeft(route.alternative));
				const arrows = [...$diagram.querySelectorAll(".dinext-diagram-edge")];
				const isReturn = (from, to) => arrows
					.find(arrow => arrow.querySelector("title").textContent === `${from} → ${to}`)
					.classList.contains("dinext-diagram-edge-return");
				expect(isReturn(route.escalation, route.approved)).to.equal(false);
				expect(isReturn(route.approved, route.start)).to.equal(true);
			});
		});
	});

	it("shows localized policies and roles on desktop transition arrows", () => {
		const users = fixture();
		const checkRows = (labels, roles) => cy.get(edgeTooltip).should("be.visible")
			.find(".dinext-diagram-edge-rule").should($rows => {
				expect($rows.get().map(row => row.textContent)).to.deep.equal(
					["All", "Any", "Minimum"].map((policy, index) => `${labels[index]} · ${roles[policy]}`),
				);
			});
		cy.login();
		cy.openDesk();
		cy.call(`${helper}.seed_diagram_edge_policies`, {}).its("body.message").then(data => {
			const { name, roles, translated_role } = data;
			const transition = arrow(data.start, data.review);
			cy.viewport(1024, 768);
			cy.login(users.diagram_reader, users.password);
			openDiagramFromActions(name, "Help");
			hoverArrow(transition);
			checkRows(["All", "Any", "Minimum 2"], roles);
			cy.get(`${diagramDialog} .dinext-diagram-details`).should("not.exist");
			cy.get(`${diagramDialog} .modal-header`).then(movePointerTo);
			cy.get(edgeTooltip).should("not.be.visible");
			cy.get(transition).then(([$arrow]) => $arrow.focus());
			checkRows(["All", "Any", "Minimum 2"], roles);
			cy.get(`${diagramDialog} .btn-modal-close`).click();

			cy.login(users.russian_user, users.password);
			openDiagramFromActions(name, /Help|Помощь/);
			cy.window().should(win => expect(win.frappe.boot.lang).to.equal("ru"));
			for (const theme of ["dark", "light"]) {
				cy.window().then(win => win.frappe.ui.set_theme(theme));
				cy.get("html").should("have.attr", "data-theme", theme);
				hoverArrow(transition);
				checkRows(["Все", "Любой", "Минимум 2"], { ...roles, Minimum: translated_role });
				cy.screenshot(`workflow-transition-rules-ru-${theme}`, { capture: "viewport" });
				cy.get(`${diagramDialog} .modal-header`).then(movePointerTo);
				cy.get(edgeTooltip).should("not.be.visible");
			}
			cy.viewport(320, 720);
			cy.get(transition).should("have.css", "display", "none");
			cy.get(edgeTooltip).should("not.be.visible");
		});
	});

	it("keeps the intermediate status selectable beside a shortcut arrow", () => {
		const data = fixture();
		cy.login();
		cy.openDesk();
		cy.call(`${helper}.seed_diagram_edge_policies`, {}).its("body.message").then(route => {
			cy.viewport(1024, 768);
			cy.login(data.user, data.password);
			openDiagramFromActions(route.name, "Help");
			const normal = arrow(route.start, route.review);
			const shortcut = arrow(route.start, route.approved);
			const description = (selector, text) => cy.get(selector).should(([target]) => {
				const label = target.ownerDocument.getElementById(target.getAttribute("aria-describedby"));
				expect(label.textContent).to.equal(text);
			});
			const shortcutRule = `Any · ${route.roles.All}`;
			hoverArrow(shortcut);
			cy.get(edgeTooltip).should("be.visible").find(".dinext-diagram-edge-rule")
				.should("have.length", 1).and("have.text", shortcutRule);
			description(shortcut, shortcutRule);
			description(normal, [
				`All · ${route.roles.All}`, `Any · ${route.roles.Any}`, `Minimum 2 · ${route.roles.Minimum}`,
			].join(". "));
			cy.get(`${diagramDialog} .modal-header`).then(movePointerTo);
			cy.get(edgeTooltip).should("not.be.visible");
			const status = `${diagramDialog} button.dinext-diagram-node[data-state="${route.review}"]`;
			cy.get(`${status} .dinext-diagram-ring`).click();
			cy.get(status).should("have.attr", "aria-pressed", "true");
		});
	});

	it("keeps the diagram keyboard-operable in Russian and both themes", () => {
		const data = fixture();
		cy.login(data.russian_user, data.password);
		cy.viewport(540, 832);
		cy.openDesk(`/app/cypress-scenario-source/${data.documents.a_form}`);
		cy.get(".dinext-workflow-help").should("be.visible").click();
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		cy.get(dialog).should("contain", "Схема процесса");
		cy.get(`${dialog} .dinext-diagram-legend`)
			.should("have.css", "justify-content", "center").and("have.css", "text-align", "center");
		for (const theme of ["dark", "light"]) {
			cy.window().then(win => win.frappe.ui.set_theme(theme));
			cy.document().its("documentElement").invoke("attr", "data-theme").should("eq", theme);
			cy.get(`${dialog} .dinext-diagram-node`).first().focus().type("{enter}");
			cy.get(`${dialog} .dinext-diagram-details`).should("contain", "Текущий раунд");
		}
	});

	it("colors each diagram icon from its Workflow State style in both themes", () => {
		cy.get(".dinext-pending-approvers .dinext-workflow-help").should("be.visible").click();
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		for (const [theme, warning, success] of [
			["light", "rgb(189, 62, 12)", "rgb(22, 121, 76)"],
			["dark", "rgb(247, 214, 189)", "rgb(202, 229, 212)"],
		]) {
			cy.window().then(win => win.frappe.ui.set_theme(theme));
			cy.document().its("documentElement").invoke("attr", "data-theme").should("eq", theme);
			for (const [state, color] of [["Scenario Waiting A", warning], ["Scenario Done A", success]]) {
				cy.get(`${dialog} .dinext-diagram-node[data-state='${state}'] feFlood`)
					.should("have.css", "flood-color", color);
			}
		}
	});

	it("uses the correct field and edit role on first render and same-type navigation", () => {
		const data = fixture();
		openSource(data.documents.a_form);
		cy.window().should(win => {
			expect(win.cur_frm.state_fieldname).to.equal(data.state_fields[0]);
			expect(win.cur_frm.read_only).to.equal(false);
		});
		cy.contains(".indicator-pill, .indicator", "Scenario Waiting A").should("be.visible");
		cy.screenshot("06-workflow-scenario-a-form");
		openSource(data.documents.b_form);
		cy.window().should(win => {
			expect(win.cur_frm.state_fieldname).to.equal(data.state_fields[1]);
			expect(win.cur_frm.states.state_fieldname).to.equal(data.state_fields[1]);
			expect(win.cur_frm.read_only).to.equal(true);
		});
		cy.contains(".indicator-pill, .indicator", "Scenario Waiting B").should("be.visible");
		cy.screenshot("07-workflow-scenario-b-form-read-only", { capture: "viewport" });
		openSource(data.documents.a_form);
		cy.window().should(win => expect(win.cur_frm.read_only).to.equal(false));
		cy.noPermissionDialog();
	});

	it("applies one shared action with distinct UUIDs and a mandatory shared comment", () => {
		const data = fixture();
		const names = [data.documents.a_list, data.documents.b_list];
		cy.window().then(win => win.frappe.set_route("List", data.doctype, "List"));
		cy.window().should(win => {
			expect(win.cur_list?.doctype).to.equal(data.doctype);
			expect(win.cur_list?.filter_area?.add).to.be.a("function");
		});
		cy.window().then(async win => {
			await win.cur_list.filter_area.clear(false);
			await win.cur_list.filter_area.set([[data.doctype, "name", "in", names]]);
			win.cur_list.last_args = null;
			await win.cur_list.refresh();
		});
		for (const name of names) cy.get(`.list-row-checkbox[data-name="${name}"]`).check({ force: true });
		cy.get(".page-container:visible .actions-btn-group button:visible").first().click();
		cy.contains(".dinext-list-workflow-item", "Approve").should("be.visible");
		cy.screenshot("08-workflow-scenario-mixed-selection");
		cy.contains(".dinext-list-workflow-item", "Approve").click();
		cy.get(".modal:visible textarea[data-fieldname='comment']").type("Cypress mixed scenario decision").blur();
		cy.screenshot("09-workflow-scenario-bulk-comment");
		cy.intercept("POST", "**/api/method/frappe.model.workflow.bulk_workflow_approval").as("mixedVote");
		cy.get(".modal:visible .btn-primary").click();
		cy.wait("@mixedVote").then(({ request }) => {
			const body = typeof request.body === "string" ? JSON.stringify(Object.fromEntries(new URLSearchParams(request.body))) : JSON.stringify(request.body);
			for (const uuid of data.uuids) expect(body).to.include(uuid);
			for (const workflow of data.workflows) expect(body).to.include(workflow);
		});
		for (let index = 0; index < names.length; index += 1) {
			cy.call("frappe.client.get_value", { doctype: data.doctype, filters: names[index], fieldname: data.state_fields[index] })
				.its(`body.message.${data.state_fields[index]}`).should("eq", `Scenario Done ${index ? "B" : "A"}`);
		}
		cy.window().should(win => {
			expect(win.frappe.dom.freeze_count).to.equal(0);
			expect(win.cur_list.page.wrapper[0].inert).to.equal(false);
		});
		cy.screenshot("10-workflow-scenario-bulk-applied");
	});

	it("prepares a distinct repeated process and submits the menu's original process identity", () => {
		const data = fixture();
		const name = data.documents.a_repeat;
		let initial;
		cy.call(contextMethod, { doctype: data.doctype, name }).then(response => { initial = response.body.message.context; });
		openSource(name);
		cy.intercept("POST", "**/api/method/frappe.model.workflow.apply_workflow").as("repeatVote");
		cy.contains(".actions-btn-group .dropdown-item", "Approve").click({ force: true });
		cy.wait("@repeatVote").then(({ request, response }) => {
			const body = typeof request.body === "string" ? Object.fromEntries(new URLSearchParams(request.body)) : request.body;
			expect(body.process_id).to.equal(initial.process_id);
			expect(response.body.message.transitioned).to.equal(true);
		});
		cy.call(contextMethod, { doctype: data.doctype, name }).then(response => {
			const next = response.body.message.context;
			expect(next.workflow).to.equal(initial.workflow);
			expect(next.process_id).to.not.equal(initial.process_id);
			expect(next.state).to.equal("Scenario Waiting A");
		});
	});

	it("discards a delayed common-action response after the selection changes", () => {
		const data = fixture();
		const names = [data.documents.a_form, data.documents.b_form];
		cy.window().then(win => win.frappe.set_route("List", data.doctype, "List"));
		cy.window().should(win => {
			expect(win.cur_list?.doctype).to.equal(data.doctype);
			expect(win.cur_list?.filter_area?.add).to.be.a("function");
		});
		cy.window().then(async win => {
			await win.cur_list.filter_area.clear(false);
			await win.cur_list.filter_area.set([[data.doctype, "name", "in", names]]);
			win.cur_list.last_args = null;
			await win.cur_list.refresh();
		});
		for (const name of names) cy.get(`.list-row-checkbox[data-name="${name}"]`).check({ force: true });
		cy.intercept("POST", "**/api/method/dinext_common.workflow_approval.api.get_common_list_transitions",
			request => request.continue(response => response.setDelay(1000))).as("delayedActions");
		cy.get(".page-container:visible .actions-btn-group button:visible").first().click();
		cy.get(`.list-row-checkbox[data-name="${names[1]}"]`).uncheck({ force: true });
		cy.wait("@delayedActions").its("response.body.message").should("have.length", 1);
		cy.get(".dinext-list-workflow-item").should("not.exist");
	});

	it("keeps Russian action labels and indicators readable while switching themes", () => {
		const data = fixture();
		cy.login(data.russian_user, data.password);
		cy.openDesk(`/app/cypress-scenario-source/${data.documents.a_form}`);
		openSource(data.documents.a_form);
		cy.window().should(win => expect(win.frappe.boot.lang).to.equal("ru"));
		for (const [index, theme] of ["light", "dark", "light"].entries()) {
			cy.window().then(win => win.frappe.ui.set_theme(theme));
			cy.document().its("documentElement").invoke("attr", "data-theme").should("eq", theme);
			cy.contains(".indicator-pill, .indicator", "Scenario Waiting A").should("be.visible");
			cy.window().then(win => {
				const translated = win.__("Approve");
				expect(translated).to.not.equal("Approve");
				cy.contains(".actions-btn-group .dropdown-item", translated).should("exist");
			});
			if (index < 2) cy.screenshot(`workflow-scenarios-ru-${theme}`, { capture: "viewport" });
		}
		cy.noPermissionDialog();
	});

	it("suggests the next order for a new Workflow and preserves a manual order", () => {
		const data = fixture();
		let nextOrder;
		cy.login(data.designer, data.password);
		cy.openDesk("/app/workflow");
		cy.call("frappe.client.get_list", {
			doctype: "Workflow", filters: { document_type: data.doctype }, fields: ["custom_selection_order"],
			order_by: "custom_selection_order desc", limit_page_length: 1,
		}).its("body.message.0.custom_selection_order").then(order => { nextOrder = Number(order) + 1; });
		cy.window().then(win => win.frappe.new_doc("Workflow"));
		cy.window().should(win => expect(win.cur_frm?.doctype).to.equal("Workflow"));
		cy.window().then(win => win.cur_frm.set_value("document_type", data.doctype));
		cy.window().should(win => expect(win.cur_frm.doc.custom_selection_order).to.equal(nextOrder));
		cy.window().then(async win => {
			await win.cur_frm.set_value("custom_selection_order", 27);
			await win.cur_frm.trigger("document_type");
		});
		cy.window().should(win => expect(win.cur_frm.doc.custom_selection_order).to.equal(27));
	});

	it("shows Workflow Scenario immediately before Workflow Approval Email", () => {
		const data = fixture();
		const name = data.workflows[0];
		const scenario = "custom_workflow_scenario_section";
		const email = "custom_workflow_approval_email_section";
		const sections = ".page-container:visible .form-section";
		cy.login(data.designer, data.password);
		cy.openDesk(`/app/workflow/${encodeURIComponent(name)}`);
		cy.window().should(win => expect(win.cur_frm?.doc?.name).to.equal(name));
		cy.window().then(win => win.cur_frm.set_value("send_email_alert", 1));

		for (const theme of ["light", "dark", "light"]) {
			cy.window().then(win => win.frappe.ui.set_theme(theme));
			cy.document().its("documentElement").invoke("attr", "data-theme").should("eq", theme);
			cy.get(`${sections}:visible`).should($sections => {
				const order = $sections.toArray().map(section => section.dataset.fieldname);
				const index = order.indexOf(scenario);
				expect(index).to.be.at.least(0);
				expect(order[index + 1]).to.equal(email);
			});
			cy.get(`${sections}[data-fieldname="${scenario}"]`).within(() => {
				cy.get('[data-fieldname="custom_selection_order"]').should("be.visible");
				cy.get('[data-fieldname="custom_activation_condition"]').should("be.visible");
			});
		}
	});

	it("shows an optional starting state while current and after the document leaves it", () => {
		const data = fixture();
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		const actions = ".actions-btn-group:visible";

		cy.login();
		cy.openDesk();
		cy.call(`${helper}.seed_optional_diagram`, {}).its("body.message").then(({ name, start, review, skipped }) => {
			const form = `/app/cypress-scenario-source/${name}`;
			const node = state => `${dialog} .dinext-diagram-node[data-state="${state}"]`;
			const openDiagram = () => {
				cy.get(`${actions} > button`).first().click();
				cy.contains(`${actions} .dropdown-item`, /Help|Помощь/).click();
			};

			cy.login(data.user, data.password);
			cy.openDesk(form);
			openDiagram();
			cy.get(node(start)).should("have.attr", "data-current", "true")
				.find(".dinext-diagram-ring").should("have.css", "outline-style", "solid");
			cy.get(node(skipped)).should("not.exist");
			cy.get(`${dialog} .modal-content`).screenshot("workflow-optional-current");

			cy.openDesk(form);
			cy.intercept("POST", "**/api/method/frappe.model.workflow.apply_workflow").as("leaveOptionalStart");
			cy.get(`${actions} > button`).first().click();
			cy.contains(`${actions} .dropdown-item`, "Approve").click();
			cy.wait("@leaveOptionalStart").its("response.body.message.transitioned").should("eq", true);
			cy.window().should(win => expect(win.cur_frm?.doc?.[data.state_fields[0]]).to.equal(review));
			openDiagram();
			cy.get(node(review)).should("have.attr", "data-current", "true");
			cy.get(node(start)).should("have.attr", "data-current", "false");
			cy.get(node(skipped)).should("not.exist");
			cy.get(`${dialog} .modal-content`).screenshot("workflow-optional-visited");
		});
	});
});

context("Workflow catalog refresh", () => {
	before(seedWorkflows);
	after(cleanupWorkflows);

	it("preserves a dirty Workflow when its catalog reloads", () => {
		const data = fixture();
		const name = data.workflows[0];
		const draftDoctype = "ToDo";
		let metadataBeforeSave;
		cy.login();
		cy.openDesk(`/app/workflow/${encodeURIComponent(name)}`);
		cy.window().should(win => {
			expect(win.cur_frm?.doc?.name).to.equal(name);
			expect(win.cur_frm.doc.workflow_name).to.equal(name);
		});

		cy.window().then(async win => {
			const frm = win.cur_frm;
			const doc = frm.doc;
			const condition = doc.custom_activation_condition;
			const transition = doc.transitions[0];
			expect(condition).to.be.a("string").and.not.be.empty;
			expect(transition.custom_parallel_approval_policy).to.equal("Any");
			await frm.set_value("custom_selection_order", 17);
			await frm.set_value("document_type", draftDoctype);
			await win.frappe.model.set_value(transition.doctype, transition.name, "custom_comment_is_required", 1);

			const { docs } = await win.frappe.call({
				method: "frappe.desk.form.load.getdoctype",
				type: "GET",
				args: { doctype: data.doctype, with_parent: 1 },
			});
			const metadata = docs.find(item => item.doctype === "DocType" && item.name === data.doctype);
			const catalogEntry = metadata?.__workflow_docs.find(item => item.doctype === "Workflow" && item.name === name);
			expect(catalogEntry, "abbreviated Workflow from the server").to.be.an("object");
			expect(catalogEntry).not.to.have.property("workflow_name");
			metadataBeforeSave = win.structuredClone(metadata);

			expect(frm.doc).to.equal(doc);
			expect(win.frappe.get_doc("Workflow", name)).to.equal(doc);
			expect(doc.workflow_name, "Workflow Name after catalog reload").to.equal(name);
			expect(doc.custom_selection_order).to.equal(17);
			expect(doc.custom_activation_condition).to.equal(condition);
			expect(doc.document_type).to.equal(draftDoctype);
			expect(doc.transitions[0]).to.equal(transition);
			expect(transition.custom_parallel_approval_policy).to.equal("Any");
			expect(transition.custom_comment_is_required).to.equal(1);

			const saved = win.frappe.get_list("Workflow", { document_type: data.doctype, is_active: 1 })
				.find(workflow => workflow.name === name);
			expect(saved, "saved Workflow in the original Document Type's catalog").to.be.an("object");
			expect(saved.transitions[0].custom_comment_is_required).to.equal(0);
			expect(win.frappe.get_list("Workflow", { document_type: draftDoctype })
				.some(workflow => workflow.name === name)).to.equal(false);
			win.frappe.workflow.setup(data.doctype);
			expect(win.frappe.workflow.get_all_transitions(data.doctype)[0].custom_comment_is_required).to.equal(0);
			await frm.set_value("document_type", data.doctype);
		});

		cy.intercept("POST", "**/api/method/frappe.desk.form.save.savedocs").as("saveWorkflow");
		cy.window().then(win => cy.wrap(win.cur_frm.page.btn_primary).should("be.visible").click());
		cy.wait("@saveWorkflow").then(({ response }) => {
			expect(response.statusCode).to.equal(200);
			expect(response.body.exc).to.be.undefined;
			const workflow = response.body.docs.find(doc => doc.doctype === "Workflow" && doc.name === name);
			expect(workflow.transitions[0].custom_comment_is_required, "saved transition").to.equal(1);
		});
		cy.window().should(win => {
			expect(win.cur_frm.is_dirty()).to.equal(false);
			expect(win.frappe.workflow.get_all_transitions(data.doctype)[0].custom_comment_is_required,
				"native Workflow cache after save").to.equal(1);
		});
		cy.window().then(win => {
			win.frappe.model.sync(metadataBeforeSave);
			expect(win.frappe.workflow.get_all_transitions(data.doctype)[0].custom_comment_is_required).to.equal(1);
			return win.cur_frm.reload_doc();
		});
		cy.window().should(win => {
			expect(win.cur_frm.doc.workflow_name).to.equal(name);
			expect(win.cur_frm.doc.custom_selection_order).to.equal(17);
			expect(win.cur_frm.doc.transitions[0].custom_comment_is_required).to.equal(1);
		});
	});

	it("opens the full Workflow after loading its catalog", () => {
		const data = fixture();
		const name = data.workflows[0];
		cy.login();
		cy.openDesk("/app/cypress-scenario-source/" + data.documents.a_form);
		cy.window().should(win => {
			expect(win.cur_frm?.doc?.name).to.equal(data.documents.a_form);
			const workflow = win.frappe.get_doc("Workflow", name);
			expect(workflow).to.be.an("object").and.not.to.have.property("workflow_name");
			expect(win.frappe.get_doc("Workflow State", workflow.states[0].state).style).to.equal("Warning");
		});
		cy.window().then(win => win.frappe.set_route("Form", "Workflow", name));
		cy.window().should(win => {
			expect(win.cur_frm?.doc?.name).to.equal(name);
			expect(win.cur_frm.doc.workflow_name).to.equal(name);
			expect(win.cur_frm.doc.custom_selection_order).to.be.a("number");
		});
	});
});
