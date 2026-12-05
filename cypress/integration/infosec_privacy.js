describe("Configurable privacy controls", () => {
	const report = "Information Security Metrics";
	const requestMethod = "dinext_common.infosec.privacy_export.request_export";
	const filter = { from_date: "2072-01-01", to_date: "2072-01-02" };
	const metricsMethod = "dinext_common.infosec.privacy_metrics.export_security_metrics";
	const url = (method) => `/api/method/${method}`;
	let fixture;

	before(() => cy.task("infosecPrivacySeed", null, { timeout: 180000 }).then((data) => { fixture = data; }));
	after(() => cy.task("infosecPrivacyCleanup", null, { timeout: 180000 }));

	function login(user) {
		cy.login(fixture.users[user], fixture.password);
	}

	function readJson(path, expected = 200) {
		return cy.request({ url: path, failOnStatusCode: false, log: false }).then((response) => {
			expect(response.status).to.eq(expected);
			return typeof response.body === "string" && expected === 200 ? JSON.parse(response.body) : response.body;
		});
	}

	it("A1–A2 records own, foreign and denied access with field names through native channels", () => {
		login("subject");
		cy.visit("/privacy-consents");
		fixture.profiles.forEach(({ policy, version }) => {
			cy.call("dinext_common.infosec.privacy_consent.set_decision", {
				policy, version, action: "accept", expected_revision: 0,
			});
		});
		readJson(fixture.profiles[1].path);
		readJson(fixture.profiles[1].foreign_path);
		cy.request(fixture.profiles[0].path).its("status").should("eq", 200);
		login("other");
		readJson(fixture.profiles[1].path, 403);
		cy.task("infosecPrivacyEvents", null, { timeout: 180000 }).then((rows) => {
			const native = rows.filter((row) => row.target_name === fixture.profiles[1].resource);
			const own = native.find((row) => row.details.relation === "own");
			const foreign = native.find((row) => row.outcome === "success" && row.details.relation === "foreign");
			const denied = native.find((row) => row.outcome === "denied");
			expect(own.details.fields).to.include("custom_department");
			expect(foreign.details.fields).to.include("custom_department");
			expect(denied.details.fields).to.be.empty;
			expect(new Set([own.request_id, foreign.request_id, denied.request_id]).size).to.eq(3);
			expect(JSON.stringify(rows)).not.to.include("Other subject");
			expect(rows.some((row) => row.target_name === fixture.profiles[0].resource &&
				row.details.channel === "website" && row.details.relation === "own")).to.be.true;
		});
	});

	it("V1–V3 issues one native subject request and returns only configured records and fields", () => {
		login("subject");
		cy.visit("/request-data");
		cy.location("pathname").should("eq", "/personal-data-downloads");
		cy.contains("h1", "Personal Data Downloads");
		cy.intercept({ method: "POST", pathname: "/", headers: { "x-frappe-cmd": requestMethod } }).as("subjectRequest");
		cy.get("#request-personal-export").click();
		cy.wait("@subjectRequest").then(({ response }) => {
			expect(response.statusCode).to.eq(200);
			const requestName = response.body.message;
			return cy.task("infosecPrivacyGenerate", requestName, { timeout: 180000 }).then(() => {
				cy.reload();
				cy.contains("a", "Download JSON").invoke("attr", "href").as("filePath");
			});
		});
		cy.get("@filePath").then((path) => {
			readJson(path).then((payload) => {
				const text = JSON.stringify(payload);
				expect(text).to.include("Research");
				expect(text).to.include("Design");
				expect(text).to.include("Synthetic privacy");
				expect(text).not.to.include("Other subject");
				expect(text).not.to.include("omit A");
				expect(text).not.to.include("private_note");
			});
			login("other");
			readJson(path, 403);
		});
	});

	it("V4 changes a custom source's selected fields in Desk and withholds the old export", () => {
		login("subject");
		cy.visit("/personal-data-downloads");
		cy.call(requestMethod).then(({ body }) => {
			cy.wrap(body.message).as("narrowedRequest");
			cy.task("infosecPrivacyGenerate", body.message, { timeout: 180000 });
		});

		login("manager");
		cy.openDesk(`/app/personal-data-source/${fixture.profiles[1].source}`);
		cy.window().should((win) => {
			expect(win.cur_frm?.doc.source_doctype).to.eq(fixture.source_doctype);
			expect(win.cur_frm?.doc.allowed_fields[0].source_field).to.eq("custom_department");
		}).then((win) => {
			const form = win.cur_frm;
			form.doc.allowed_fields[0].source_field = "private_note";
			form.dirty();
			return form.save();
		});
		cy.window().its("cur_frm.doc.allowed_fields.0.source_field").should("eq", "private_note");

		login("subject");
		cy.get("@narrowedRequest").then((name) => readJson(
			`${url("dinext_common.infosec.privacy_export.download")}?request_name=${name}`, 403
		));
	});

	it("M3 applies the journal and exporter grants to the report and both output formats", () => {
		login("auditor");
		cy.openDesk(`/app/query-report/${encodeURIComponent(report)}`);
		cy.contains("Completed Sign-in Attempts").should("be.visible");
		cy.contains("Download Metrics as Excel").should("not.exist");
		cy.call(metricsMethod, { filters: filter }, { failOnStatusCode: false }).its("status").should("eq", 403);

		login("exporter");
		cy.openDesk(`/app/query-report/${encodeURIComponent(report)}`);
		cy.contains("Download Metrics as Excel").should("be.visible");
		cy.call(metricsMethod, { filters: filter }).its("body.message").should((metrics) => {
			expect(metrics).to.include({ ...filter, login_attempts: 0, personal_data_accesses: 0 });
			expect(metrics).not.to.have.property("rows");
		});
		cy.window().its("frappe.csrf_token").then((csrf) => {
			cy.request({
				url: url("dinext_common.infosec.privacy_metrics.download_security_metrics"),
				method: "POST", body: { filters: filter }, encoding: "binary",
				headers: { "X-Frappe-CSRF-Token": csrf },
			}).then((response) => {
				expect(response.headers["content-disposition"]).to.include(".xlsx");
				expect(response.body.slice(0, 2)).to.eq("PK");
			});
		});
	});

	it("R3 serializes a new role conflict rule against a concurrent native assignment", () => {
		cy.task("infosecPrivacyRace", null, { timeout: 180000 }).should("eq", true);
	});
});
