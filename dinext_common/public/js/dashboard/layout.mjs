export const catalogExcludedKinds = new Set(["section", "spacer"]);
export const mobileQuery = "(max-width: 600px)";

export function fitsContent(row, mobileFit = false) {
	if (row.kind === "spacer") return false;
	return row.auto_height ?? (row.kind === "section" ? !row.h : mobileFit);
}

// A card stretches to the tallest neighbour on its own line, never to a different row.
export function cardRows(items, columns, gap, step) {
	const rows = [];
	let y = 0;
	for (let i = 0; i < items.length; i += columns) {
		const line = items.slice(i, i + columns);
		const height = Math.max(...line.map((item) => item.height)) + gap;
		const h = Math.max(1, Math.ceil(height / step));
		for (const [x, { id }] of line.entries()) rows.push({ id, x, y, w: 1, h });
		y += h;
	}
	return rows;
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

// Use the same horizontal placements as the saved layout. A measured height
// can only push later tiles down, including when the grid is static.
export function stackGrowingRows(nodes) {
	const placed = [];
	for (const node of nodes.sort((left, right) => left.y - right.y || left.x - right.x)) {
		for (const earlier of placed) {
			if (node.x >= earlier.x + earlier.w || earlier.x >= node.x + node.w) continue;
			node.y = Math.max(node.y, earlier.y + earlier.h);
		}
		placed.push(node);
	}
}

export function fillVacancies(positions, vacancies, columns) {
	const ordered = (a, b) => a.y - b.y || a.x - b.x;
	const nodes = [...positions.values()].sort(ordered);
	const slots = [...vacancies];
	let previous;
	for (const node of nodes) {
		slots.sort(ordered);
		const index = slots.findIndex((slot) => {
			if (ordered(slot, node) >= 0 || (previous && ordered(slot, previous) <= 0)) return false;
			if (node.w > slot.w || node.h > slot.h || slot.x + node.w > columns) return false;
			return !nodes.some((other) => other !== node &&
				slot.x < other.x + other.w && other.x < slot.x + node.w &&
				slot.y < other.y + other.h && other.y < slot.y + node.h);
		});
		if (index >= 0) {
			const [slot] = slots.splice(index, 1);
			const { x, y, w, h } = node;
			slots.push({ x, y, w, h });
			Object.assign(node, { x: slot.x, y: slot.y });
		}
		previous = node;
	}
	return positions;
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
		data, id, changed, app, settings, source_settings, can_reset, positioned, legacy_roles, unavailable, stacked, x, y, h, w, parent,
		auto_height, inherit_spacing, ...config
	} = row;
	if (!includePosition) return config;
	return auto_height == null
		? { ...config, w, h, parent }
		: { ...config, w, h, parent, auto_height };
}

// A provider can reserve space for optional apps. Compact only the initial, unedited rows.
export function fitDefaultRows(rows, columns = 12) {
	if (rows.some((r) => r.parent || r.x == null || r.y == null || !r.w || !r.h)) return rows;
	// A new band starts below every tile in the previous one. Inside a band,
	// shorter tiles can share a column while their taller neighbour grows.
	const bands = [];
	for (const row of [...rows].sort((a, b) => a.y - b.y || a.x - b.x)) {
		if (!bands.length || row.y >= bands.at(-1).bottom) {
			bands.push({ bottom: row.y, cells: new Map() });
		}
		const band = bands.at(-1);
		const cell = band.cells.get(row.x) || [];
		const previous = cell.at(-1);
		if (previous && (previous.w !== row.w || previous.y + previous.h > row.y)) return rows;
		cell.push(row);
		band.cells.set(row.x, cell);
		band.bottom = Math.max(band.bottom, row.y + row.h);
	}
	const result = [];
	let y = 0;
	for (const { cells } of bands) {
		const group = [...cells.values()].sort((a, b) => a[0].x - b[0].x);
		const width = group.reduce((sum, [row]) => sum + row.w, 0);
		if (width > columns) return rows;
		let x = 0, weight = 0, bottom = y;
		for (const cell of group) {
			weight += cell[0].w;
			const end = Math.round(weight * columns / width);
			let top = y;
			for (const row of cell) {
				result.push({ ...row, x, y: top, w: end - x, stacked: top > y });
				top += row.h;
			}
			bottom = Math.max(bottom, top);
			x = end;
		}
		y = bottom;
	}
	return result;
}
