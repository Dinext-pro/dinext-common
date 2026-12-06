describe("Information Security workspace", () => {
	const workspace = "/app/information-security";
	const application = "Application Audit Journal";
	const administrative = "Administrative Audit Journal";
	const card = ".dinext-workspace-hub__card";
	const sidebar = `.sidebar-item-container a[href="${workspace}"]`;
	const query = "frappe.desk.query_report.run";
	const management = "dinext_common.infosec.management";
	const contextDialog = ".modal.show[data-audit-investigation-context]";
	const contextButton = (eventId) => `button[data-audit-context-event="${eventId}"]`;
	let fixture;

	before(() => cy.task("infosecWorkspaceSeed", null, { timeout: 180000 }).then((data) => { fixture = data; }));
	after(() => cy.task("infosecWorkspaceCleanup", null, { timeout: 180000 }));

	function login(role) {
		return cy.login(fixture.users[role], fixture.password);
	}

	function reportPath(name) {
		return `/app/query-report/${encodeURIComponent(name)}`;
	}

	function openWorkspace() {
		cy.openDesk("/app/dinext");
		cy.get(sidebar).scrollIntoView().click();
		cy.location("pathname").should("eq", workspace);
	}

	function report(name, eventIds) {
		cy.window().should((win) => {
			const journal = win.frappe.query_report;
			expect(journal?.report_name).to.equal(name);
			expect(journal?.data?.map((row) => row.event_id)).to.have.members(eventIds);
		});
	}

	function filter(reportName, name, value) {
		cy.window().should((win) => {
			const journal = win.frappe.query_report;
			expect(journal?.report_name).to.eq(reportName);
			expect(journal?.report_doc?.name).to.eq(reportName);
			expect(journal?.report_settings).to.equal(win.frappe.query_reports[reportName]);
			expect(journal?.get_filter(name, false)).to.exist;
			expect(journal.$loading.is(":visible")).to.be.false;
		}).then((win) => win.frappe.query_report.set_filter_value(name, value));
	}

	function denied(method, args) {
		return cy.call(method, args, { failOnStatusCode: false }).then((response) => {
			expect(response.status).to.be.oneOf([403, 417]);
			expect(response.body.message).to.be.undefined;
		});
	}

	function fieldHelp(fieldname, example, container = "") {
		const field = `${container}[data-fieldname="${fieldname}"]`;
		cy.contains(`${field} .help-box, ${field} .grid-description`, example).should("be.visible");
	}

	it("explains audit policy and access rule values in Desk", () => {
		login("policy");
		openWorkspace();
		cy.contains(card, "Information Security Settings").click();
		cy.window().its("frappe.boot.lang").should("eq", "en");

		for (const theme of ["dark", "light"]) {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
			fieldHelp("retention_days", "180 days");
			fieldHelp("archive_adapter", "private_directory");
		}

		fieldHelp("scope", "Target Type to Task");
		cy.contains(".form-section-description", "choose retention before enabling audit").should("be.visible");
		fieldHelp("collector_adapter", "https_collector");
		fieldHelp("event_types", "client.portal.profile_read");
		const scope = '[data-fieldname="scope"]';
		cy.get(`${scope} .grid-add-row`).click();
		cy.get(`${scope} .grid-body .rows .grid-row`).last().find(".btn-open-row").click();
		const row = `${scope} .grid-row-open `;
		fieldHelp("target_name", "TASK-0001", row);
		fieldHelp("operation", "reading its list", row);
	});

	it("shows Russian privacy instructions with the original example identifiers", () => {
		login("policy_russian");
		cy.openDesk("/app/information-security-settings");
		cy.window().its("frappe.boot.lang").should("eq", "ru");
		fieldHelp("enable_subject_exports", "запросить приватный JSON в Desk или на сайте");
		fieldHelp("enable_subject_exports", "источник ПДн для User с полем first_name");
		fieldHelp("incompatible_roles", "«Автор отчёта»");

		for (const [doctype, examples] of [
			["Personal Data Source", [
				["relation_type", "Employee.user_id"],
				["allowed_fields", "выберите first_name и last_name"],
			]],
			["Privacy Resource", [
				["website_route", "/portal/contact/{name}"],
				["rpc_method", "Введите полное имя"],
			]],
			["Privacy Consent Version", [
				["policy", "Сохраните черновик и проведите документ"],
				["audience", "укажите Customer для портала клиентов"],
				["resources", "выберите portal-profile"],
			]],
		]) {
			cy.window().then((win) => win.frappe.new_doc(doctype));
			cy.window().its("cur_frm.doctype").should("eq", doctype);
			for (const [fieldname, example] of examples) {
				fieldHelp(fieldname, example);
			}
		}

		cy.window().then((win) => win.frappe.set_route("Form", "Privacy Consent Policy", fixture.consent_policy));
		cy.window().its("cur_frm.doc.name").should("eq", fixture.consent_policy);
		cy.contains(".form-section-description", "ключ portal-profile выбирают в форме версии согласия").should("be.visible");
		fieldHelp("revision", "Например, после публикации");
	});

	it("creates a consent policy and changes the terms by publishing a new version", () => {
		const policy = fixture.new_consent_policy;
		const openPolicy = () => cy.window().then((win) => win.frappe.set_route("Form", "Privacy Consent Policy", policy));
		const primaryAction = (label) => {
			cy.scrollTo("top", {ensureScrollable: false});
			return cy.contains(".page-head .primary-action:visible", label);
		};
		const field = (name) => `[data-fieldname="${name}"]`;
		const choose = (name, value) => {
			cy.get(`${field(name)} input:visible`).type(value);
			cy.contains(`${field(name)} [role="option"]`, value).click();
		};
		const saveDraft = (terms) => {
			cy.get(`${field("terms")} textarea:visible`).clear().type(terms).blur();
			cy.window().its("cur_frm.doc.terms").should("eq", terms);
			cy.window().then((win) => win.cur_frm.save());
		};

		login("policy");
		openWorkspace();
		cy.contains(card, "Privacy Consent Policies").click();
		primaryAction(/Add Privacy Consent Policy|New/).click({scrollBehavior: false});
		cy.get('input[data-fieldname="policy_key"]:visible').type(policy);
		primaryAction("Save").click({scrollBehavior: false});
		cy.window().its("cur_frm.doc.name").should("eq", policy);
		cy.get('input[data-fieldname="policy_key"]:visible').should("not.exist");
		primaryAction("Save").should("not.exist");

		for (const revision of [1, 2]) {
			cy.window().then((win) => win.frappe.new_doc("Privacy Consent Version"));
			cy.window().its("cur_frm.doctype").should("eq", "Privacy Consent Version");
			choose("policy", policy);
			choose("audience", "Information Security Auditor");
			choose("resources", fixture.consent_resource);
			cy.get(`${field("purpose")} input:visible`).type(`Synthetic purpose ${revision}`);
			saveDraft(`Synthetic terms ${revision}`);
			if (revision === 2) {
				saveDraft("Revised synthetic terms");
			}
			cy.window().then((win) => { win.cur_frm.savesubmit(); });
			cy.contains(".modal.show .btn-primary", "Yes").click();
			cy.window().its("cur_frm.doc.docstatus").should("eq", 1);
			cy.window().its("cur_frm.doc.terms").should("eq", revision === 2 ? "Revised synthetic terms" : "Synthetic terms 1");
			cy.window().its("cur_frm.doc.name").as(`published-${revision}`, {type: "static"});
			cy.get(`${field("terms")} textarea:visible`).should("not.exist");
			openPolicy();
			cy.window().its("cur_frm.doc.name").should("eq", policy);
			cy.window().then((win) => win.cur_frm.reload_doc());
			cy.window().its("cur_frm.doc.revision").should("eq", revision);
			cy.get(`@published-${revision}`).then((version) => {
				cy.window().its("cur_frm.doc.active_version").should("eq", version);
			});
		}

		login("auditor");
		openWorkspace();
		cy.contains(card, "Privacy Consent Policies").should("not.exist");
		denied("frappe.desk.form.load.getdoc", {doctype: "Privacy Consent Policy", name: policy});
	});

	it("UI-01 investigates events and correlates results from an archived generation", () => {
		const events = fixture.lifecycle;
		login("auditor");
		openWorkspace();
		cy.contains(card, application).click();
		cy.location("pathname").should("eq", reportPath(application));
		filter(application, "generation", events.generation);
		report(application, [events.application, events.related]);
		filter(application, "outcome", "denied");
		report(application, [events.application]);
		cy.contains(".report-wrapper a", events.session_id).scrollIntoView().click();
		cy.location("search").should("include", `session_id=${events.session_id}`);
		report(application, [events.application, events.related]);
		filter(application, "event_id", "ffffffffffffffffffffffffffffffff");
		report(application, []);
		cy.contains(".msg-box", "Nothing to show").should("be.visible");

		cy.intercept({ method: "GET", pathname: `/api/method/${query}`, query: { report_name: administrative } })
			.as("openAdministrativeJournal");
		cy.window().then((win) => win.frappe.set_route("information-security"));
		cy.contains(card, administrative).click();
		cy.get("@openAdministrativeJournal.all").should((requests) => {
			expect(requests.some(({ response }) => response?.statusCode === 200)).to.be.true;
		});
		filter(administrative, "request_id", events.request_id);
		report(administrative, [events.administrative]);
		cy.noPermissionDialog();
	});

	it("CTX-05 filters both journals and opens the context of a permitted event", () => {
		const events = fixture.lifecycle;
		const context = events.contexts.application;
		login("auditor");
		openWorkspace();
		cy.contains(card, application).click();
		filter(application, "generation", events.generation);
		report(application, [events.application, events.related]);
		cy.get(contextButton(events.related)).should("be.visible");
		for (const name of ["subject_id", "target_id", "trace_id", "gateway_request_id"]) {
			filter(application, name, context[name]);
			report(application, [events.application]);
			filter(application, name, "");
			report(application, [events.application, events.related]);
		}

		cy.intercept("POST", `**/api/method/${management}.read_audit_events`).as("readContext");
		cy.get(contextButton(events.application)).focus().type("{enter}");
		cy.wait("@readContext").its("response.body.message.rows.0.context").should("deep.equal", context);
		cy.get(contextDialog).should("be.visible");
		cy.contains(`${contextDialog} dt`, "Gateway Request ID").next("dd").should("have.text", context.gateway_request_id);
		cy.contains(`${contextDialog} dt`, "HTTP Status").next("dd").should("have.text", "403");
		cy.get(`${contextDialog} .btn-modal-close`).click();
		cy.focused().should("have.attr", "data-audit-context-event", events.application);

		cy.window().then((win) => win.frappe.set_route("information-security"));
		cy.contains(card, administrative).click();
		filter(administrative, "trace_id", events.contexts.administrative.trace_id);
		report(administrative, [events.administrative]);
		cy.get(contextButton(events.administrative)).click();
		cy.wait("@readContext").its("response.body.message.rows.0.context").should("deep.equal", events.contexts.administrative);
		cy.contains(`${contextDialog} dt`, "Target ID").next("dd").should("have.text", events.contexts.administrative.target_id);
		cy.get(`${contextDialog} .btn-modal-close`).click();
		cy.noPermissionDialog();
	});

	it("UI-02 enforces each operational role and rejects the next operation after revocation", () => {
		const events = fixture.lifecycle;
		const search = { filters: { event_id: events.application }, report_name: application };
		const adminSearch = { filters: { event_id: events.administrative }, report_name: administrative };
		const request = { stream: "application", filters: search.filters };
		const adminRequest = { stream: "administrative", filters: adminSearch.filters };
		const snapshot = { snapshot_id: fixture.snapshot_id };

		login("auditor");
		openWorkspace();
		cy.contains(card, application).should("be.visible");
		cy.contains(card, administrative).should("be.visible");
		for (const label of ["Information Security Settings", "Audit Rotation", "Audit Export", "Workspace Layout"]) {
			cy.contains(card, label).should("not.exist");
		}
		cy.call(query, search).its("body.message.result.0.event_id").should("eq", events.application);
		cy.call(query, adminSearch).its("body.message.result.0.event_id").should("eq", events.administrative);
		for (const streamRequest of [request, adminRequest]) {
			denied(`${management}.export_audit_events`, streamRequest);
		}
		for (const reportRequest of [search, adminSearch]) {
			denied("frappe.desk.query_report.export_query", { ...reportRequest, file_format_type: "CSV" });
			denied("frappe.core.doctype.prepared_report.prepared_report.make_prepared_report", reportRequest);
		}
		for (const [doctype, eventId] of [
			["Application Audit Event", events.application], ["Administrative Audit Event", events.administrative],
		]) {
			for (const api of ["/api/v1/resource", "/api/v2/document"]) {
				cy.request({
					url: `${api}/${encodeURIComponent(doctype)}/${eventId}`,
					failOnStatusCode: false,
				}).then((response) => {
					expect(response.status).to.eq(403);
					expect(response.body.data).to.be.undefined;
				});
			}
		}
		denied("frappe.desk.desk_page.getpage", { name: "audit-rotation" });

		cy.contains(card, "Deletion Snapshots").click();
		cy.location("pathname").should("eq", "/app/audit-snapshots");
		cy.get('[data-fieldname="snapshot_id"] input').type(fixture.snapshot_id);
		cy.contains("button", "Open Snapshot").click();
		cy.contains("pre", fixture.snapshot_title).should("be.visible");

		login("auditor_revoke");
		openWorkspace();
		cy.contains(card, application).click();
		filter(application, "event_id", events.application);
		report(application, [events.application]);
		cy.get(contextButton(events.application)).should("be.visible");
		cy.task("infosecWorkspaceRevoke");
		cy.request("/api/method/frappe.auth.get_logged_user").its("body.message").should("eq", fixture.users.auditor_revoke);
		cy.intercept("POST", `**/api/method/${management}.read_audit_events`).as("revokedContext");
		cy.get(contextButton(events.application)).click();
		cy.wait("@revokedContext").its("response").should(({ statusCode, body }) => {
			expect(statusCode).to.be.oneOf([403, 417]);
			expect(body.message).to.be.undefined;
		});
		cy.get(contextDialog).should("not.exist");
		denied(query, search);
		denied(query, adminSearch);
		denied(`${management}.read_snapshot`, snapshot);
		denied("dinext_common.workspace_hub.get_workspace_hub", { settings_name: "Information Security" });

		login("policy");
		openWorkspace();
		cy.contains(card, "Audit Rotation").should("not.exist");
		cy.contains(card, "Information Security Settings").click();
		cy.window().should((win) => expect(win.cur_frm?.doctype).to.equal("Information Security Settings"));
		denied(query, search);
		denied(`${management}.get_rotation_status`, { stream: "application" });

		login("rotation");
		openWorkspace();
		cy.contains(card, "Information Security Settings").should("not.exist");
		cy.contains(card, "Audit Rotation").click();
		cy.contains("button", "Request Rotation").should("be.visible");
		cy.contains("dt", "Generation").should("be.visible");
		denied(query, search);
		denied(`${management}.export_audit_events`, request);
		denied(`${management}.get_integrity_status`);

		login("layout");
		openWorkspace();
		cy.contains(card, "Workspace Layout").click();
		cy.window().should((win) => expect(win.cur_frm?.doc.name).to.equal("Information Security"));
		cy.contains("button", "Save").should("not.be.disabled");
		denied(query, search);
		denied(`${management}.read_snapshot`, snapshot);

		login("exporter");
		openWorkspace();
		cy.call("dinext_common.infosec.workspace.get_export_streams").its("body.message").should("deep.equal", []);
		cy.contains(card, "Audit Export").should("not.exist");
		denied(query, search);
		for (const streamRequest of [request, adminRequest]) {
			denied(`${management}.export_audit_events`, streamRequest);
		}

		login("auditor_exporter");
		openWorkspace();
		cy.contains(card, "Audit Export").click();
		cy.intercept("POST", `**/api/method/${management}.export_audit_events`).as("downloadAudit");
		const streamSelect = '[data-fieldname="stream"] select';
		cy.get(streamSelect).find("option").should("have.length", 2);
		for (const stream of ["application", "administrative"]) {
			const eventId = events[stream];
			const expected = { event_id: eventId, schema_version: 2, context: events.contexts[stream] };
			cy.get(streamSelect).select(stream);
			cy.get('[data-fieldname="trace_id"] input').clear().type(expected.context.trace_id);
			cy.contains("button", "Download JSON").click();
			cy.wait("@downloadAudit").its("response.body.message.rows.0").should("deep.include", expected);
			cy.readFile(`${Cypress.config("downloadsFolder")}/${stream}-audit-${eventId}.json`)
				.its("0").should("deep.include", expected);
		}

		login("ordinary");
		cy.openDesk("/app/dinext");
		cy.get(sidebar).should("not.exist");
		denied("frappe.desk.desktop.get_desktop_page", { page: JSON.stringify({ name: "Information Security", title: "Information Security", public: 1 }) });
		denied(query, search);
		denied(`${management}.get_rotation_status`, { stream: "application" });

		// The disposable CI site supplies Administrator credentials.
		if (Cypress.env("sid") || Cypress.env("adminPassword")) cy.login();
		cy.request({
			url: "/api/resource/Audit%20Journal%20State/application", failOnStatusCode: false,
		}).its("status").should("eq", 403);
		cy.request({
			url: "/api/method/frappe.core.doctype.prepared_report.prepared_report.download_attachment",
			qs: { dn: fixture.prepared_report }, failOnStatusCode: false,
		}).its("status").should("eq", 403);
	});

	it("UI-03 shows localized cards and a theme-aware workspace icon", () => {
		for (const [user, language, title, outcome, journals, contextLabels] of [
			["auditor", "en", "Information Security", "Outcome", [
				[application, "Find related events by session or request."],
				[administrative, "See who made each change and which fields changed."],
			], ["Investigation Context", "Open Context", "Subject ID"]],
			["russian", "ru", "Информационная безопасность", "Результат", [
				["Прикладной журнал аудита", "Находите связанные события по сеансу или запросу."],
				["Административный журнал аудита", "Проверяйте, кто выполнил операцию и какие поля изменились."],
			], ["Контекст расследования", "Открыть контекст", "ID субъекта"]],
		]) {
			const [contextTitle, buttonLabel, subjectLabel] = contextLabels;
			login(user);
			openWorkspace();
			cy.window().its("frappe.boot.lang").should("eq", language);
			cy.get(sidebar).should("contain.text", title);
			for (const theme of ["dark", "light"]) {
				cy.window().then((win) => win.frappe.ui.set_theme(theme));
				cy.get("html").should("have.attr", "data-theme", theme);
				cy.get(`${sidebar} .sidebar-item-icon svg`).should("be.visible").and(($icon) => {
					const svg = $icon[0];
					const lock = svg.querySelector("use");
					expect(lock.getAttribute("href")).to.eq("#es-line-lock");
					expect(lock.getBBox().width).to.be.greaterThan(0);
					expect(svg.ownerDocument.querySelector("#es-line-lock path").getAttribute("fill"))
						.to.eq("var(--icon-stroke)");
				});
				for (const [label, description] of journals) {
					cy.contains(card, label)
						.should("be.visible")
						.find(".dinext-workspace-hub__card-description")
						.should("be.visible")
						.and("contain.text", description);
				}
			}
			cy.contains(card, journals[0][0]).click();
			filter(application, "event_id", fixture.lifecycle.application);
			report(application, [fixture.lifecycle.application]);
			cy.window().should((win) => {
				expect(win.frappe.query_report.get_filter("subject_id").df.label).to.eq(subjectLabel);
			});
			cy.get(".report-wrapper").should("be.visible");
			cy.get(contextButton(fixture.lifecycle.application)).should("have.text", buttonLabel).click();
			for (const theme of ["dark", "light"]) {
				cy.window().then((win) => win.frappe.ui.set_theme(theme));
				cy.get("html").should("have.attr", "data-theme", theme);
				cy.contains(".dt-cell", outcome).should("exist");
				cy.get(contextDialog).should("be.visible").and("have.attr", "aria-label", contextTitle);
				cy.contains(`${contextDialog} dt`, subjectLabel).next("dd")
					.should("be.visible").and("have.text", fixture.lifecycle.contexts.application.subject_id);
			}
			cy.get(`${contextDialog} .btn-modal-close`).click();
			cy.noPermissionDialog();
		}
	});

	it("UI-04 retains site layout, client metadata and role profiles after two migrations", () => {
		const expected = { disabled_standard: 1, custom_section: 1, client_report: 1, custom_doctype: 1, role_profile: true };
		cy.task("infosecWorkspaceCustomize").should("deep.equal", expected);
		for (let repeat = 0; repeat < 2; repeat++) {
			cy.task("infosecWorkspaceMigrate", null, { timeout: 435000 }).should("deep.equal", expected);
		}
		for (const user of ["auditor", "client"]) {
			login(user);
			openWorkspace();
			cy.contains("h3", "Audit Workspace Acceptance").parent().within(() => {
				cy.contains(card, application).should("be.visible");
				cy.contains(card, fixture.client_report).should("be.visible");
			});
			cy.contains(card, administrative).should("not.exist");
			cy.contains(card, fixture.client_report).click();
			cy.window().should((win) => expect(win.frappe.get_route()).to.include(fixture.custom_doctype));
		}
	});

	it("UI-05 uses canonical scope fields and filters target suggestions by role", () => {
		const metadata = "dinext_common.infosec.settings.search_scope_metadata";
		const scope = '[data-fieldname="scope"]';
		const row = `${scope} .form-in-grid:visible`;
		const field = (name) => `${row} .frappe-control[data-fieldname="${name}"]`;
		const rotationRole = "Information Security Archive Operator";
		const application = "dinext_common";
		const target = "audit-rotation";

		login("ordinary");
		cy.request({
			url: `/api/method/${metadata}`, qs: { doctype: "Role", txt: rotationRole }, failOnStatusCode: false,
		}).its("status").should("eq", 403);

		login("policy");
		openWorkspace();
		cy.contains(card, "Information Security Settings").click();
		cy.get(`${scope} .grid-add-row`).click();
		cy.window().then((win) => {
			const editor = win.cur_frm.fields_dict.scope.grid.get_row(-1);
			editor.toggle_view(true);
			return win.frappe.model.set_value(editor.doc.doctype, editor.doc.name, "target_kind", "Page");
		});
		cy.get(`${field("application")} input:visible`).type(application);
		cy.contains(`${field("application")} .awesomplete li`, application).click();
		cy.get(`${field("role")} input:visible`).type(rotationRole);
		cy.contains(`${field("role")} [role="option"]`, rotationRole).click();
		cy.get(`${field("target_type")} input:visible`).type(target);
		cy.contains(`${field("target_type")} .awesomplete li`, target).click();
		cy.get(`${field("operation")} select:visible`).select("read");
		cy.get(`${field("operation")} select`).find("option").then(($options) => {
			const operations = [...$options].map((option) => option.value);
			expect(operations).to.include("read");
			expect(operations).to.not.include("page");
			expect(operations).to.not.include("report");
		});
		cy.get(`${field("target_name")} input:visible`).should("not.exist");
		cy.window().should((win) => {
			const rule = win.cur_frm.doc.scope.at(-1);
			expect(rule).to.include({
				target_kind: "Page", application, role: rotationRole, target_type: target, operation: "read",
			});
		});
		cy.call(metadata, {
			doctype: "Page", txt: target, filters: { application, role: "Information Security Policy Manager" },
		}).its("body.message").should("deep.equal", []);

		cy.get(`${field("target_kind")} select:visible`).select("Report");
		cy.get(`${field("target_name")} input:visible`).should("not.exist");
		cy.get(`${field("operation")} select:visible`).should("have.value", "read");
		cy.get(`${field("target_kind")} select:visible`).select("DocType");
		cy.get(`${field("target_name")} input:visible`).should("be.visible");
	});
});
