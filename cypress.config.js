const sidebarTests = require("./cypress.sidebar.config.cjs");

module.exports = {
	trashAssetsBeforeRuns: false,
	includeShadowDom: true,
	defaultCommandTimeout: 120000,
	pageLoadTimeout: 120000,
	requestTimeout: 180000,
	responseTimeout: 180000,
	viewportWidth: 1440,
	viewportHeight: 900,
	video: false,
	retries: {
		runMode: 0,
		openMode: 0,
	},
	e2e: {
		setupNodeEvents(on, config) {
			sidebarTests.e2e.setupNodeEvents(on, config);
			const { execFileSync } = require("node:child_process");
			const path = require("node:path");
			const site = process.env.FRAPPE_SITE || "localhost";
			const run = (method, args = [], timeout = 180000) => {
				const output = execFileSync("bench", ["--site", site, "execute", method, ...args], {
					cwd: process.env.FRAPPE_BENCH_DIR || path.resolve(__dirname, "../.."), encoding: "utf8", timeout,
					env: { ...process.env, DEV_SERVER: "1" },
				});
				return JSON.parse(output.trim().split("\n").at(-1));
			};
			const runFixture = (method, module = "approval_workspace_ui", timeout, args = []) => {
				const url = run("frappe.utils.get_site_url", ["--args", JSON.stringify([site])]);
				if (new URL(url).origin !== new URL(config.baseUrl).origin) {
					throw new Error("The Cypress base URL must match the local fixture site.");
				}
				const benchArgs = args.length ? ["--args", JSON.stringify(args)] : [];
				return run(`dinext_common.tests.${module}.${method}`, benchArgs, timeout);
			};
			const scenarioFixture = (method, args) => runFixture(method, "workflow_scenario_ui", 300000, args);
			const actionDeskFixture = (method) => runFixture(method, "ui_test_helpers", 300000);
			on("task", {
				checklistSeed: () => runFixture("seed", "checklist_ui"),
				checklistCleanup: (doctype) => runFixture("cleanup", "checklist_ui", 180000, [doctype]),
				checklistSample: (args) => runFixture("add_sample", "checklist_ui", 180000, args),
				dashboardSidebarSeed: () => runFixture("seed", "dashboard_sidebar_ui"),
				dashboardSidebarCleanup: (tag) => runFixture("cleanup", "dashboard_sidebar_ui", 180000, [tag]),
				portalCabinetSeed: () => runFixture("seed", "portal_cabinet_ui"),
				portalRecordsSeed: () => runFixture("seed", "portal_cabinet_ui", 180000, [1]),
				leavePlanningSeed: () => runFixture("seed", "portal_cabinet_ui", 300000, [1, 1]),
				leavePlanningAdvance: (key) => runFixture("advance_notice", "portal_cabinet_ui", 180000, [key]),
				portalCabinetCleanup: (key) => runFixture("cleanup", "portal_cabinet_ui", 180000, [key]),
				portalDeskSeed: () => runFixture("seed", "portal_desk_ui"),
				organizationChartSeed: () => runFixture("seed", "organization_chart_ui"),
				organizationChartWidgetSeed: () => runFixture("seed", "organization_chart_ui", 180000, [true]),
				organizationChartCleanup: (run) => runFixture("cleanup", "organization_chart_ui", 180000, [run]),
				portalDeskCleanup: () => runFixture("cleanup", "portal_desk_ui"),
				portalDeskOrdinaryNotes: () => runFixture("ordinary_notes", "portal_desk_ui"),
				portalDeskSetPublic: (args) => run("dinext_common.tests.portal_desk_ui.set_public",
					["--args", JSON.stringify(args)]),
				corporateNewsSeed: () => runFixture("seed", "corporate_news_ui"),
				corporateNewsWidgetSeed: () => runFixture("seed_widget", "corporate_news_ui"),
				corporateNewsCleanup: () => runFixture("cleanup", "corporate_news_ui"),
				corporateNewsPublishUrgent: () => runFixture("publish_urgent", "corporate_news_ui"),
				corporateNewsWithdrawUrgent: () => runFixture("withdraw_urgent", "corporate_news_ui"),
				myCompanySeed: () => runFixture("seed", "my_company_ui"),
				myCompanyCleanup: (run) => runFixture("cleanup", "my_company_ui", 180000, [run]),
				myCompanyResetPersonalLayout: (run) => runFixture("reset_personal_layout", "my_company_ui", 180000, [run]),
				myCompanyResetSharedLayout: (run) => runFixture("reset_shared_layout", "my_company_ui", 180000, [run]),
				myCompanyHideAnniversaries: (run) => runFixture("hide_anniversaries", "my_company_ui", 180000, [run]),
				infosecAuditSeed: () => runFixture("seed", "infosec_audit_ui"),
				infosecAuditCleanup: () => runFixture("cleanup", "infosec_audit_ui"),
				infosecAuditResults: () => runFixture("results", "infosec_audit_ui"),
				infosecAuditRevoke: () => runFixture("revoke_support", "infosec_audit_ui"),
				infosecAuditGrant: () => runFixture("grant_support", "infosec_audit_ui"),
				infosecPrivacySeed: () => runFixture("seed", "infosec_privacy_ui"),
				infosecPrivacyCleanup: () => runFixture("cleanup", "infosec_privacy_ui"),
				infosecPrivacyReviseConsent: (policy) => runFixture("revise_consent", "infosec_privacy_ui", 180000, [policy]),
				infosecPrivacyEvents: () => runFixture("access_events", "infosec_privacy_ui"),
				infosecPrivacyFeatures: ({ controls, exports }) => run("dinext_common.tests.infosec_privacy_ui.set_features",
					["--args", JSON.stringify([Number(controls), Number(exports)])]),
				infosecPrivacyRace: () => runFixture("role_assignment_race", "infosec_privacy_ui"),
				infosecPrivacyGenerate: (request) => run("dinext_common.tests.infosec_privacy_ui.generate_request",
					["--args", JSON.stringify([request])]),
				infosecWorkspaceSeed: () => runFixture("seed", "infosec_workspace_ui"),
				infosecWorkspaceCleanup: () => runFixture("cleanup", "infosec_workspace_ui"),
				infosecWorkspaceRevoke: () => runFixture("revoke", "infosec_workspace_ui"),
				infosecWorkspaceCustomize: () => runFixture("customize", "infosec_workspace_ui"),
				infosecWorkspaceMigrate: () => runFixture("migrate", "infosec_workspace_ui", 420000),
				workflowScenariosSeed: () => scenarioFixture("seed"),
				workflowScenariosCleanup: () => scenarioFixture("cleanup"),
				workflowConfigurationSeed: () => scenarioFixture("seed_configuration"),
				workflowConfigurationSourceSeed: (label) => scenarioFixture("seed_configuration_source", [label]),
				workflowOrdinarySourceSeed: () => scenarioFixture("seed_ordinary_source"),
				workflowNativeSeed: () => scenarioFixture("seed_native_workflow"),
				workflowActionDeskSeed: () => actionDeskFixture("seed_workflow_action_desk"),
				workflowActionDeskCleanup: () => actionDeskFixture("cleanup_workflow_action_desk"),
				workflowStyleSeed: () => runFixture("seed_workflow_styles", "workflow_style_ui", 300000),
				workflowStyleCleanup: () => runFixture("cleanup_workflow_styles", "workflow_style_ui", 300000),
				emailLayoutSeed: () => runFixture("seed", "workflow_email_refinement_ui"),
				emailLayoutCleanup: () => runFixture("cleanup", "workflow_email_refinement_ui"),
				emailLayoutPreviews: () => runFixture("previews", "workflow_email_refinement_ui"),
				deadlineSeed: () => runFixture("seed", "workflow_deadline_ui"),
				deadlineCleanup: () => runFixture("cleanup", "workflow_deadline_ui"),
				deadlinePreviews: () => runFixture("previews", "workflow_deadline_ui"),
				deadlineDiagnostics: () => runFixture("diagnostics", "workflow_deadline_ui"),
				emailProfileSeed: () => runFixture("seed", "workflow_email_ui"),
				emailProfileCleanup: () => runFixture("cleanup", "workflow_email_ui"),
				approvalAuditSeed: () => runFixture("seed", "approval_audit_ui"),
				approvalAuditCleanup: () => runFixture("cleanup", "approval_audit_ui"),
				approvalWorkspaceSeed: () => runFixture("seed"),
				approvalWorkspaceCleanup: () => runFixture("cleanup"),
			});
			return config;
		},
		baseUrl: "http://localhost:8000",
		specPattern: "cypress/integration/**/*.js",
		supportFile: "cypress/support/e2e.js",
		testIsolation: true,
	},
};
