import assert from "node:assert/strict";
import test from "node:test";
import { pack, delta, fitsContent, stage, template, fitDefaultRows, stackGrowingRows, fillVacancies, cardRows } from "../dinext_common/public/js/dashboard/layout.mjs";

// GridStack's UMD entry point expects a browser global, even for its DOM-free engine.
globalThis.self = globalThis;
const { default: GridStack } = await import("gridstack/dist/gridstack-all.js");
const project = (rows, slots, columns = 12) =>
	fillVacancies(pack(rows, columns), slots, new GridStack.Engine({ column: columns }), rows);

test("automatic heights follow the tallest card in each visible row and wrap without gaps", () => {
	const cards = [54, 91, 48, 52, 81].map((height, id) => ({ id, height }));
	const positions = (columns) => cardRows(cards, columns, 10, 32).map(({ x, y, h }) => [x, y, h]);
	assert.deepEqual(positions(2), [[0, 0, 4], [1, 0, 4], [0, 4, 2], [1, 4, 2], [0, 6, 3]]);
	assert.deepEqual(positions(1).map(([, y]) => y), [0, 2, 6, 8, 10]);
	assert.deepEqual(positions(5).map(([, y, h]) => [y, h]), Array(5).fill([0, 4]));
});

test("editing after reset retains only changes made since reset", () => {
	const reset = stage({ accent: "blue" }, null);
	assert.equal(reset, null);
	assert.deepEqual(stage(stage(reset, { title: "Updated" }), { x: 2 }), {
		reset: true,
		title: "Updated",
		x: 2,
	});
});

test("personal positions take precedence over shared positions and new content", () => {
	const result = pack([
		{ id: "new", w: 4, h: 2 },
		{ id: "shared", x: 0, y: 0, w: 4, h: 2 },
		{ id: "mine", x: 0, y: 0, w: 4, h: 2, positioned: true },
	]);
	assert.deepEqual(
		[...result.values()].map(({ id, x }) => [id, x]),
		[
			["mine", 0],
			["shared", 4],
			["new", 8],
		]
	);
});

test("sections support five columns without mutating desktop settings", () => {
	const rows = Array.from({ length: 9 }, (_, id) => ({ id, kind: "navigation" }));
	const original = structuredClone(rows);
	assert.deepEqual(
		[...pack(rows, 5).values()].map((p) => p.x),
		[0, 1, 2, 3, 4, 0, 1, 2, 3]
	);
	assert.equal(pack(rows, 1).get(1).y, 6);
	assert.deepEqual(rows, original);
});

test("saving a template excludes position, derived values and records", () => {
	assert.deepEqual(
		template({
			id: "r",
			kind: "liked",
			parent: "a",
			x: 2,
			w: 8,
			auto_height: true,
			title: "Mine",
			data: { items: ["secret"] },
		}),
		{ kind: "liked", title: "Mine" }
	);
});

test("duplicating a section keeps its spacing choice without copying the editor state", () => {
	const section = { kind: "section", title: "Links", spacing: "spacious", columns: 5 };
	assert.deepEqual(template({ ...section, inherit_spacing: false }), section);
});

test("sections fit by default and respect an existing fixed height or explicit mode", () => {
	assert.equal(fitsContent({ kind: "section" }), true);
	assert.equal(fitsContent({ kind: "section", h: 12 }, true), false);
	assert.equal(fitsContent({ kind: "section", h: 12, auto_height: true }), true);
	assert.equal(fitsContent({ kind: "section", auto_height: false }), false);
	assert.equal(fitsContent({ kind: "chart", h: 5 }), false);
	assert.equal(fitsContent({ kind: "chart", h: 5 }, true), true);
	assert.equal(fitsContent({ kind: "chart", h: 5, auto_height: false }, true), false);
	assert.equal(fitsContent({ kind: "spacer", auto_height: true }, true), false);
});

test("duplicating placed widgets preserves both height modes and the manual height", () => {
	for (const auto_height of [true, false]) {
		const widget = { id: "r", kind: "paragraph", h: 8, auto_height };
		const layout = template(widget, true);
		assert.equal(layout.h, 8);
		assert.equal(layout.auto_height, auto_height);
		assert.equal("id" in layout, false);
		assert.equal("auto_height" in template(widget), false);
	}
});

test("keep only explicit changes, including deliberate clears", () => {
	assert.deepEqual(delta({ title: "old", accent: "red" }, { title: "old", accent: "", icon: "", y: 0 }), {
		accent: "",
		y: 0,
	});
});

test("natural flow never moves later shortcuts above their heading", () => {
	const result = pack([
		{ id: "first", kind: "shortcut", w: 4 },
		{ id: "heading", kind: "header" },
		{ id: "second", kind: "shortcut", w: 4 },
	]);
	assert.ok(result.get("second").y >= result.get("heading").y + result.get("heading").h);
});

test("a new widget flows around a personal position", () => {
	const placements = pack([
		{ id: "new", kind: "navigation", w: 4, h: 4 },
		{ id: "saved", kind: "navigation", w: 4, h: 4, x: 0, y: 0, positioned: true },
	]);
	assert.deepEqual(placements.get("saved"), { id: "saved", x: 0, y: 0, w: 4, h: 4 });
	assert.deepEqual(placements.get("new"), { id: "new", x: 4, y: 0, w: 4, h: 4 });
});

test("measured sections move following tiles down without changing their columns", () => {
	const rows = [
		{ id: "analytics", x: 0, y: 0, w: 12, h: 15 },
		{ id: "employees", x: 0, y: 1, w: 6, h: 4 },
		{ id: "search", x: 6, y: 1, w: 6, h: 3 },
	];
	stackGrowingRows(rows);
	assert.deepEqual(rows.map(({ x, y }) => [x, y]), [[0, 0], [0, 15], [6, 15]]);
});

test("vacancies shift fitting widgets without widening or reordering them", () => {
	const rows = [
		{ id: "before", x: 0, y: 0, w: 3, h: 2 },
		{ id: "after", x: 6, y: 0, w: 3, h: 2 },
		{ id: "last", x: 9, y: 0, w: 3, h: 2 },
	];
	const slots = [{ x: 3, y: 0, w: 3, h: 2 }];
	const result = project(rows, slots);
	assert.deepEqual([...result.values()].map(({ x, w }) => [x, w]), [[0, 3], [3, 3], [6, 3]]);
	assert.equal(rows[1].x, 6);
	assert.equal(slots.length, 1);
});

test("a full-width tile can use adjacent vacancies and the previous tile's remaining space", () => {
	const rows = [
		{ id: "top", x: 0, y: 0, w: 12, h: 2 },
		{ id: "short", x: 7, y: 10, w: 5, h: 4 },
		{ id: "wide", x: 0, y: 27, w: 12, h: 10 },
	];
	const slots = [
		{ x: 0, y: 2, w: 7, h: 12 }, { x: 7, y: 2, w: 5, h: 8 },
		{ x: 0, y: 14, w: 7, h: 13 }, { x: 7, y: 14, w: 5, h: 13 },
	];
	const result = project(rows, slots);
	assert.deepEqual(result.get("wide"), { id: "wide", x: 0, y: 6, w: 12, h: 10 });
	assert.equal(rows[2].y, 27);
});

test("default layouts can fill hidden rows on both sides of an unoccupied band", () => {
	const rows = [
		{ id: "top", x: 0, y: 0, w: 12, h: 2 },
		{ id: "short", x: 7, y: 11, w: 5, h: 4 },
		{ id: "wide", x: 0, y: 35, w: 12, h: 10 },
	];
	const slots = [
		{ x: 0, y: 2, w: 7, h: 12 }, { x: 7, y: 2, w: 5, h: 8 },
		{ x: 0, y: 14, w: 7, h: 13 }, { x: 7, y: 15, w: 5, h: 13 },
		{ x: 0, y: 45, w: 12, h: 13 },
	];
	const engine = new GridStack.Engine({ column: 12 });
	assert.equal(project(rows, slots).get("wide").y, 35);
	const compact = fillVacancies(pack(rows), slots, engine, rows, { preserveGaps: false });
	assert.deepEqual(compact.get("wide"), { ...rows[2], y: 6 });
	assert.equal(fillVacancies(pack(rows), [], engine, rows, { preserveGaps: false }).get("wide").y, 35);
	const spacer = { id: "space", kind: "spacer", x: 0, y: 28, w: 12, h: 2 };
	const spaced = [...rows, spacer];
	const result = fillVacancies(pack(spaced), slots, engine, spaced, { preserveGaps: false });
	assert.equal(result.get("space").y, 28);
	assert.ok(result.get("wide").y >= spacer.y + spacer.h);
});

test("a saved layout reuses the gap between filtered tiles in one column", () => {
	const rows = [
		{ id: "top", x: 0, y: 0, w: 12, h: 2 },
		{ id: "short", x: 7, y: 13, w: 5, h: 4 },
		{ id: "wide", x: 0, y: 33, w: 12, h: 10 },
	];
	const slots = [
		{ x: 0, y: 2, w: 7, h: 12 }, { x: 7, y: 2, w: 5, h: 11 },
		{ x: 0, y: 17, w: 7, h: 16 }, { x: 7, y: 17, w: 5, h: 16 },
	];
	assert.equal(project(rows, slots).get("wide").y, 6);
	const measured = slots.map((slot, index) => index === 0 ? { ...slot, measured: true } : slot);
	assert.equal(project(rows, measured).get("wide").y, 17);
});

test("partial moves preserve unrelated gaps, explicit spacers and a later manual position", () => {
	const rows = [
		{ id: "first", x: 0, y: 5, w: 3, h: 2 },
		{ id: "next", x: 0, y: 7, w: 3, h: 4 },
		{ id: "space", kind: "spacer", x: 0, y: 11, w: 5, h: 2 },
		{ id: "last", x: 2, y: 16, w: 3, h: 4, positioned: true },
	];
	const result = project(rows, [{ x: 0, y: 0, w: 3, h: 5 }], 5);
	assert.deepEqual(rows.map(({ id }) => [result.get(id).x, result.get(id).y]), [[0, 0], [0, 2], [0, 11], [2, 16]]);
});

test("a growing neighbour does not swap columns when a hidden band is removed", () => {
	const slots = [{ x: 0, y: 0, w: 6, h: 10 }, { x: 6, y: 0, w: 6, h: 10 }];
	for (const h of [2, 9, 14]) {
		const rows = [
			{ id: "left", x: 0, y: 10, w: 6, h: 6 }, { id: "right", x: 6, y: 10, w: 6, h: 8 },
			{ id: "button", x: 0, y: 16, w: 6, h: 2 },
			{ id: "course", x: 0, y: 18, w: 6, h: 5 }, { id: "requests", x: 6, y: 18, w: 6, h },
			{ id: "calendar", x: 0, y: 23, w: 6, h: 9 },
		];
		const result = project(rows, slots);
		for (const row of rows) assert.deepEqual(result.get(row.id), { ...row, y: row.y - 10 });
	}
});

test("a filtered action closes only its own column after a whole band disappears", () => {
	const slots = [
		{ x: 0, y: 0, w: 3, h: 5 }, { x: 3, y: 0, w: 3, h: 5 },
		{ x: 0, y: 8, w: 3, h: 1 },
	];
	const rows = [
		{ id: "left", x: 0, y: 5, w: 3, h: 3 }, { id: "right", x: 3, y: 5, w: 3, h: 4 },
		{ id: "next", x: 0, y: 9, w: 3, h: 2 }, { id: "list", x: 3, y: 9, w: 3, h: 4 },
		{ id: "last", x: 0, y: 11, w: 3, h: 6 },
	];
	const result = project(rows, slots, 6);
	assert.deepEqual(rows.map(({ id }) => [result.get(id).x, result.get(id).y]), [
		[0, 0], [3, 0], [0, 3], [3, 4], [0, 5],
	]);
});

test("a shorter card's released space does not pull a later card out of its column", () => {
	const rows = [
		{ id: "wide", x: 0, y: 0, w: 7, h: 6 },
		{ id: "queue", x: 7, y: 0, w: 5, h: 5 },
		{ id: "feedback", x: 7, y: 9, w: 5, h: 4 },
		{ id: "below", x: 0, y: 12, w: 7, h: 3 },
	];
	const slots = [
		{ x: 0, y: 6, w: 7, h: 6 },
		{ x: 7, y: 5, w: 5, h: 3 },
		{ x: 7, y: 13, w: 5, h: 12 },
	];
	assert.deepEqual(project(rows, slots).get("feedback"), rows[2]);
});

test("a vacancy cannot erase a deliberate gap in another column or below a group", () => {
	const rows = [
		{ id: "right", x: 3, y: 1, w: 3, h: 2 },
		{ id: "lower", x: 0, y: 7, w: 3, h: 1 },
	];
	const slots = [{ x: 0, y: 0, w: 2, h: 3 }];
	assert.deepEqual([...project(rows, slots, 6).values()], rows);
	assert.deepEqual([...project(rows, [], 6).values()], rows);
});

test("reset and edit keep only the explicit settings", () => {
	assert.deepEqual(delta({ title: "Existing" }, { title: "Existing", text: "", w: 6 }), { w: 6 });
	assert.deepEqual(stage(null, { w: 6 }), { reset: true, w: 6 });
});

test("a reusable template omits the live data and page position", () => {
	assert.deepEqual(
		template({
			id: "one",
			kind: "chart",
			data: { points: [7] },
			source_settings: { record: { doctype: "Dashboard Chart", name: "Summary" } },
			x: 4,
			y: 3,
			target: "Summary",
		}),
		{ kind: "chart", target: "Summary" },
	);
});

test("missing optional providers leave no empty cells or rows in the default viewer", () => {
	const rows = [
		{ id: "profile", x: 0, y: 0, w: 6, h: 2 },
		{ id: "button", x: 9, y: 0, w: 3, h: 2 },
		{ id: "leave", x: 8, y: 12, w: 4, h: 6 },
	];
	assert.deepEqual(fitDefaultRows(rows).map(({ x, y, w }) => [x, y, w]), [[0, 0, 8], [8, 0, 4], [0, 2, 12]]);
	assert.equal(rows[2].w, 4);
	const nested = [...rows, { parent: "profile" }];
	assert.equal(fitDefaultRows(nested), nested);
});

test("short cards share a column next to a taller card in the default reader", () => {
	const overview = { id: "overview", x: 0, y: 2, w: 7, h: 12 };
	const queue = { id: "queue", x: 7, y: 2, w: 5, h: 8 };
	const review = { id: "review", x: 7, y: 10, w: 5, h: 4 };
	const chart = { id: "chart", x: 0, y: 14, w: 12, h: 10 };
	const fit = (...tiles) => fitDefaultRows(tiles).map(({ id, w, stacked }) => [id, w, !!stacked]);
	assert.deepEqual(fit(chart, review, queue, overview), [
		["overview", 7, false], ["queue", 5, false], ["review", 5, true], ["chart", 12, false],
	]);
	assert.deepEqual(fit(overview, review), [["overview", 7, false], ["review", 5, false]]);
	assert.deepEqual(fit(queue, review), [["queue", 12, false], ["review", 12, false]]);
	assert.deepEqual(fit(overview, chart), [["overview", 12, false], ["chart", 12, false]]);
	assert.equal(review.y, 10);
	assert.equal(review.stacked, undefined);
});

test("irregular provider columns keep their original GridStack geometry", () => {
	const rows = [
		{ id: "left", x: 0, y: 0, w: 6, h: 8 },
		{ id: "right", x: 6, y: 0, w: 6, h: 4 },
		{ id: "narrow", x: 6, y: 4, w: 3, h: 4 },
	];
	assert.equal(fitDefaultRows(rows), rows);
});
