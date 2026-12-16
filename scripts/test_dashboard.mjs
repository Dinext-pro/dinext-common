import assert from "node:assert/strict";
import test from "node:test";

import { delta, pack, stage, template } from "../dinext_common/public/js/dashboard/layout.mjs";

test("a new widget flows around a personal position", () => {
	const placements = pack([
		{ id: "new", kind: "navigation", w: 4, h: 4 },
		{ id: "saved", kind: "navigation", w: 4, h: 4, x: 0, y: 0, positioned: true },
	]);
	assert.deepEqual(placements.get("saved"), { id: "saved", x: 0, y: 0, w: 4, h: 4 });
	assert.deepEqual(placements.get("new"), { id: "new", x: 4, y: 0, w: 4, h: 4 });
});

test("reset and edit keep only the explicit settings", () => {
	assert.deepEqual(delta({ title: "Existing" }, { title: "Existing", text: "", w: 6 }), { w: 6 });
	assert.deepEqual(stage(null, { w: 6 }), { reset: true, w: 6 });
});

test("a reusable template omits the live data and page position", () => {
	assert.deepEqual(
		template({ id: "one", kind: "chart", data: { points: [7] }, x: 4, y: 3, target: "Summary" }),
		{ kind: "chart", target: "Summary" },
	);
});
