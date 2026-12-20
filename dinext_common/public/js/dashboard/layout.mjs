export const catalogExcludedKinds = new Set(["section", "spacer"]);
export const mobileQuery = "(max-width: 600px)";

export function fitsContent(row, mobileFit = false) {
	if (row.kind === "spacer") return false;
	return row.auto_height ?? (row.kind === "section" ? !row.h : mobileFit);
}

// GridStack is the interactive editor. Pack the desktop layout before mounting so
// newly introduced widgets can never displace an explicitly placed personal widget.
const defaults = {
	section: [12, 8],
	recent: [12, 4],
	frequent: [12, 4],
	header: [12, 3],
	paragraph: [12, 4],
	spacer: [12, 2],
	chart: [6, 12],
	custom_block: [6, 8],
	onboarding: [12, 10],
	quick_list: [4, 10],
	card: [4, 8],
	shortcut: [3, 4],
	number_card: [3, 6],
	navigation: [3, 6],
	create: [3, 3],
};

export function pack(rows, columns = 12) {
	const placed = [];
	let cursor = { x: 0, y: 0 };
	const rank = (row) => (row.positioned ? 0 : row.x != null && row.y != null ? 1 : 2);
	for (const row of [...rows].sort((a, b) => rank(a) - rank(b))) {
		const [width, height] = defaults[row.kind] || [4, 7];
		const w = Math.min(columns, row.w || (columns === 12 ? width : 1));
		const h = row.h || height;
		let x = Math.min(columns - w, row.x || 0);
		let y = row.y || 0;
		const flow = row.x == null && row.y == null;
		if (flow) {
			x = cursor.x;
			y = cursor.y;
			if (x + w > columns) {
				x = 0;
				y++;
			}
		}
		let hit;
		const overlaps = (p) => x < p.x + p.w && p.x < x + w && y < p.y + p.h && p.y < y + h;
		while ((hit = placed.find(overlaps))) {
			x = hit.x + hit.w;
			if (x + w > columns) {
				x = 0;
				y++;
			}
		}
		if (flow) cursor = { x: x + w, y };
		placed.push({ id: row.id, x, y, w, h });
	}
	return new Map(placed.map((item) => [item.id, item]));
}

export function delta(original, values) {
	return Object.fromEntries(
		Object.entries(values).filter(
			([key, value]) =>
				value !== undefined && value !== original[key] && !(value === "" && original[key] == null)
		)
	);
}

export function stage(pending, values) {
	if (values === null) return null;
	return pending === null ? { reset: true, ...values } : { ...pending, ...values };
}

export function template(row, includePosition = false) {
	const {
		data, id, changed, app, settings, source_settings, can_reset, positioned, legacy_roles, x, y, h, w, parent,
		auto_height, ...config
	} = row;
	if (!includePosition) return config;
	return auto_height == null
		? { ...config, w, h, parent }
		: { ...config, w, h, parent, auto_height };
}

// A provider can reserve space for optional apps. Compact only the initial, unedited rows.
export function fitDefaultRows(rows, columns = 12) {
	if (rows.some((r) => r.parent || r.x == null || r.y == null || !r.w || !r.h)) return rows;
	const groups = new Map();
	for (const row of [...rows].sort((a, b) => a.y - b.y || a.x - b.x)) {
		if (!groups.has(row.y)) groups.set(row.y, []);
		groups.get(row.y).push(row);
	}
	const result = [];
	let y = 0;
	for (const group of groups.values()) {
		const width = group.reduce((sum, row) => sum + row.w, 0);
		if (width > columns) return rows;
		let x = 0, weight = 0;
		for (const row of group) {
			weight += row.w;
			const end = Math.round(weight * columns / width);
			result.push({ ...row, x, y, w: end - x });
			x = end;
		}
		y += Math.max(...group.map((row) => row.h));
	}
	return result;
}
