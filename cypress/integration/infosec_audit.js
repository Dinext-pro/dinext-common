// Copyright (c) 2026, Dinext and contributors
// For license information, please see license.txt

describe("Information Security native auditing", () => {
	let data;

	before(() => {
		cy.task("infosecAuditSeed", null, { log: false, timeout: 180000 }).then((fixture) => {
			data = fixture;
		});
	});

	after(() => cy.task("infosecAuditCleanup", null, { timeout: 180000 }));

	it("USR-01 records native login and logout including the presented login and session start", () => {
		cy.request({
			url: "/api/method/login", method: "POST",
			body: { usr: data.actor, pwd: "synthetic-incorrect-password" },
			failOnStatusCode: false, log: false,
		}).its("status").should("eq", 401);
		cy.login(data.actor, data.password);
		cy.request("/api/method/logout");
		cy.task("infosecAuditResults").then((rows) => {
			const own = rows.filter((row) => row.target_name === data.actor);
			const denied = own.find((row) => row.kind === "session.login" && row.outcome === "denied" && row.details.login === data.actor);
			expect(denied?.context).to.include({ auth_method: "password", http_status: 401, result_code: "credentials_denied" });
			const success = own.find((row) => row.kind === "session.login" && row.outcome === "success");
			expect(success?.session_id).to.match(/^[a-f0-9]+$/);
			expect(success.context).to.include({ auth_method: "password", subject_type: "user" });
			expect(success.context.subject_id).to.be.a("string");
			const logout = own.filter((row) => row.kind === "session.logout" && row.session_id === success.session_id);
			expect(logout).to.have.length(1);
			expect(logout[0].outcome).to.eq("success");
			expect(logout[0].details.started_at).to.be.a("string");
			expect(logout[0].context).to.include({ auth_method: "session_cookie", subject_id: success.context.subject_id });
		});
	});

	it("USR-02 records native Desk and REST decisions for the same protected document", () => {
		const name = encodeURIComponent(data.issue);
		cy.login(data.actor, data.password);
		cy.request({
			url: "/api/method/frappe.desk.form.load.getdoc",
			qs: { doctype: "Issue", name: data.issue },
		}).its("status").should("eq", 200);
		cy.request(`/api/v2/document/Issue/${name}/`).its("status").should("eq", 200);

		cy.login(data.ordinary, data.password);
		cy.request({
			url: `/api/resource/Issue/${name}/`, failOnStatusCode: false,
		}).its("status").should("eq", 403);

		cy.task("infosecAuditResults").then((rows) => {
			const own = rows.filter((row) => row.target_name === data.issue && row.kind === "object.access");
			const targetIds = new Set();
			for (const [actor, channel, outcome] of [
				[data.actor, "desk", "success"], [data.actor, "rest", "success"], [data.ordinary, "rest", "denied"],
			]) {
				const event = own.find((row) => row.actor === actor && row.details.channel === channel && row.outcome === outcome);
				expect(event).to.exist;
				expect(event.context).to.include({ auth_method: "session_cookie", target_kind: "document" });
				if (outcome === "success") {
					expect(event.details.document_created_at).to.be.a("string");
					expect(event.context.target_id).to.be.a("string");
					targetIds.add(event.context.target_id);
				} else {
					expect(event.details.document_created_at).to.be.undefined;
					expect(event.context).to.include({ http_status: 403, result_code: "http_403" });
				}
			}
			expect(targetIds.size).to.eq(1);
		});
	});

	it("USR-03 correlates one physical confirmation and enforces the source identity", () => {
		const receive = ({ api_key, api_secret }, payload) => cy.request({
			url: "/api/method/dinext_common.infosec.external_events.ingest_external_event",
			method: "POST",
			headers: { Authorization: `token ${api_key}:${api_secret}` },
			body: { payload },
			failOnStatusCode: false,
			log: false,
		});
		cy.login(data.actor, data.password);
		cy.request({
			url: "/printview", qs: { doctype: "Issue", name: data.issue },
		}).then((print) => {
			expect(print.status).to.eq(200);
			const reference = print.headers["x-dinext-audit-operation"];
			expect(reference).to.match(/^[a-f0-9]+$/);
			const payload = {
				source_id: data.source_id, event_id: "sample-print", kind: "output.printed", outcome: "success",
				occurred_at: new Date().toISOString(), operation_id: reference, details: { device: "Test queue" },
			};
			cy.clearAllCookies();
			receive(data.actor_key, payload).its("status").should("eq", 403);
			receive(data.source_key, payload).then(({ status, body }) => {
				expect(status).to.eq(200);
				const id = body.message.event_id;
				expect(id).to.be.a("string");
				receive(data.source_key, payload).its("body.message.event_id").should("eq", id);
				receive(data.source_key, { ...payload, outcome: "failure" }).its("status").should("be.gte", 400);
			});
			cy.task("infosecAuditResults").then((rows) => {
				const source = rows.filter((row) => row.kind === "output.printed" && row.details.operation_id === reference);
				expect(source).to.have.length(1);
				expect(source[0].actor).to.eq(data.actor);
				expect(source[0].target_name).to.eq(data.issue);
				const origin = rows.find((row) => row.name === reference);
				expect(source[0].context).to.include({
					auth_method: "api_key", subject_id: origin.context.subject_id, target_id: origin.context.target_id,
				});
				expect(source[0].context.reporter_id).to.be.a("string").and.not.eq(origin.context.subject_id);
			});
		});
	});

	it("USR-02 rechecks access before reopening a cached form after role revocation", () => {
		cy.login(data.actor, data.password);
		cy.openDesk(`/app/issue/${encodeURIComponent(data.issue)}`);
		cy.window().its("cur_frm.doc.name").should("equal", data.issue);
		cy.window().then((win) => win.frappe.set_route("List", "Issue", "List"));
		cy.location("pathname").should("match", /^\/app\/issue(?:\/view\/list)?\/?$/);

		cy.task("infosecAuditRevoke");
		cy.request("/api/method/frappe.auth.get_logged_user").its("body.message").should("eq", data.actor);
		cy.intercept({ pathname: "/api/method/frappe.desk.form.load.getdoc" }).as("reopen");
		cy.window().then((win) => win.frappe.set_route("Form", "Issue", data.issue));
		cy.wait("@reopen").its("response.statusCode").should("equal", 403);
		cy.task("infosecAuditResults").then((rows) => {
			const denials = rows.filter((row) => row.target_name === data.issue && row.actor === data.actor
				&& row.kind === "object.access" && row.outcome === "denied" && row.details.channel === "desk");
			expect(denials).to.have.length(1);
		});
		cy.task("infosecAuditGrant");
	});
});
