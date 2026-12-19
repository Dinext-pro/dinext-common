import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const script = readFileSync(new URL("../dinext_common/public/js/desk_attendance.js", import.meta.url), "utf8");

test("a tracked workspace opens while Desk is resolving its starting route", () => {
	const workspaceName = "My Company";
	const visits = [];
	let route = null;
	let ready;
	let onRouteChange;
	vm.runInNewContext(script, {
		$: () => ({ on: (_event, callback) => (ready = callback) }),
		document: { body: {}, hidden: false, addEventListener() {}, removeEventListener() {} },
		MutationObserver: class {
			observe() {}
			disconnect() {}
		},
		setTimeout: () => 1,
		clearTimeout() {},
		crypto: globalThis.crypto,
		frappe: {
			boot: { dinext_attendance: [workspaceName] },
			get_route: () => route,
			router: { on: (_event, callback) => (onRouteChange = callback) },
			workspace: {
				_page: { name: workspaceName, title: workspaceName, public: 1, dinext_dashboard: 1 },
				body: [{ getClientRects: () => [{}], querySelector: () => null }],
				dashboard: { name: workspaceName, view: {}, host: { isConnected: true } },
			},
			call: (request) => visits.push(request),
		},
	});

	assert.doesNotThrow(ready);
	assert.equal(visits.length, 0);

	route = ["Workspaces", workspaceName];
	onRouteChange();
	onRouteChange();
	assert.equal(visits.length, 1);
	assert.equal(visits[0].method, "dinext_common.portal.attendance.record_visit");
	assert.equal(visits[0].args.workspace, workspaceName);
});
