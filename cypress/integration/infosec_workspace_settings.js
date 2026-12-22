import { card, openWorkspace, denied } from "../support/infosec_workspace";

describe("Information Security workspace", () => {
	let fixture;

	before(() => cy.task("infosecWorkspaceSeed", null, { timeout: 180000 }).then((data) => { fixture = data; }));
	after(() => cy.task("infosecWorkspaceCleanup", null, { timeout: 180000 }));

	function login(role) {
		return cy.login(fixture.users[role], fixture.password);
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
