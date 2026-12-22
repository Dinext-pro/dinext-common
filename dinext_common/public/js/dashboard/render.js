import { bindTour } from "./tour";
import { GridStack } from "gridstack";
import {
	fitDefaultRows, pack, delta, catalogExcludedKinds, fitsContent, mobileQuery, stackGrowingRows, fillVacancies, cardRows,
} from "./layout.mjs";
import { make_icon, mountWidgetHeading, navigation, sectionAnchors, clear_tour_anchors } from "./navigation";

const nav = ["navigation", "create", "recent", "frequent", "assigned", "liked", "attention"];
const history = ["recent", "frequent"];
const lists = ["assigned", "liked", "attention"];
const cellHeight = 32;

export function element(tag, className, text) {
	const node = document.createElement(tag);
	node.className = className;
	if (text) node.textContent = text;
	return node;
}

export function skeleton() {
	const placeholder = element("div", "dx-skeleton");
	placeholder.setAttribute("role", "status");
	placeholder.setAttribute("aria-label", __("Loading..."));
	placeholder.append(element("span", ""), element("span", ""), element("span", ""));
	return placeholder;
}

// Desk widget constructors launch their own async work and don't expose a ready promise.
const ready = {
	number_card: (widget) => widget.body.find(".number").length,
	quick_list: (widget) => widget.body.find(".quick-list-item, .list-no-data-state").length,
	chart: (widget) => widget.dashboard_chart || widget.empty?.is(":visible"),
	custom_block: (widget) => widget.body[0].shadowRoot || widget.body[0].childElementCount,
};

function waitForWidget(instance, kind, disposers) {
	const complete = ready[kind];
	if (!complete || complete(instance)) return;
	return new Promise((resolve, reject) => {
		const stop = () => {
			observer.disconnect();
			clearTimeout(timeout);
		};
		const done = () => {
			stop();
			resolve();
		};
		const observer = new MutationObserver(() => {
			if (complete(instance)) done();
		});
		observer.observe(instance.body[0], { subtree: true, childList: true, attributes: true });
		const timeout = setTimeout(() => {
			stop();
			reject(new Error(__("Unable to load widget.")));
		}, 30000);
		disposers.push(done);
	});
}

export function button(label, callback, icon) {
	const node = element("button", "btn btn-default btn-xs");
	node.type = "button";
	node.title = __(label);
	node.setAttribute("aria-label", __(label));
	if (icon) node.innerHTML = frappe.utils.icon(icon, "sm");
	else node.textContent = __(label);
	node.onclick = callback;
	return node;
}

function decorate(node, row) {
	node.dataset.widgetId = row.id;
	node.dataset.kind = row.kind;
	node.classList.add("dx-widget");
	if (row.accent)
		node.style.setProperty("--dx-accent-color", `var(--text-on-${row.accent}, var(--text-color))`);
	if (row.background)
		node.style.setProperty("--dx-background-color", `var(--bg-${row.background}, var(--card-bg))`);
	for (const key of ["density", "align", "border", "accent", "background"]) {
		if (row[key]) node.dataset[key] = row[key];
	}
	return node;
}

export class View {
	constructor(editor, host, result, editing) {
		Object.assign(this, { editor, host, result, editing });
		this.restrictions = result.restrictions;
		this.disposers = [];
		this.loading = [];
		this.grids = new Map();
		const theme = new MutationObserver(() => {
			for (const grid of this.grids.keys()) {
				grid.margin(this.gridMargin(grid.el));
				this.scheduleHeight(grid);
			}
		});
		theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "style", "class"] });
		this.disposers.push(() => theme.disconnect());
		this.pendingHeights = new Set();
		this.rows = result.fit_default_rows ? fitDefaultRows(result.widgets) : result.widgets;
		this.byId = new Map(this.rows.map((row) => [row.id, row]));
		this.root = element("div", "dinext-workspace-hub");
		this.root.classList.toggle("dx-mobile-fit", Boolean(result.mobile_fit_content));
		this.root.classList.toggle("dx-compact-cards", Boolean(result.compact_cards));
		this.root.dataset.settingsName = editor.name;
		const top = this.rows.filter((row) => !row.parent);
		if ((result.mobile_navigation_columns || result.mobile_fit_content) && host.classList.contains("dinext-dashboard"))
			this.watchCompactNavigation(top);
		host.append(this.root);
		if (top.length) this.renderGroup(this.root, top);
		else this.root.append(element("p", "text-muted", __("No available directions.")));
		if (!editing && host.classList.contains("dinext-dashboard")) {
			this.disposers.push(bindTour(this.root, this.prepareTour()));
		}
	}

	async prepareTour() {
		if (this.loading.length) await Promise.all(this.loading);
		if (this.root.isConnected) sectionAnchors(this.root);
	}

	destroy() {
		cancelAnimationFrame(this.heightFrame);
		clear_tour_anchors(this.root);
		this.disposers.reverse().forEach((dispose) => dispose());
		this.root.remove();
	}

	// In automatic mode sections use the original fluid card and list layout.
	renderGroup(host, rows, section) {
		if (!rows.length) return;
		// Unmodified provider rows follow the tallest visible card. Saved geometry uses GridStack.
		if (!section && this.rows !== this.result.widgets && this.editor.positioning !== true) {
			const grid = element("div", "dx-grid dx-reading-rows");
			host.append(grid);
			let cell;
			for (const row of rows) {
				if (!row.stacked) {
					cell = element("div", "grid-stack-item dx-fit-mobile-height");
					cell.style.setProperty("--dx-span", row.w);
					grid.append(cell);
				}
				const content = element("div", "grid-stack-item-content");
				const body = element("div", "dx-body");
				cell.append(content);
				content.append(body);
				if (this.editing) this.readingControls(content, row);
				if (row.unavailable) content.style.minBlockSize = `${row.h * cellHeight}px`;
				this.draw(body, row);
			}
			return;
		}
		if (!section && this.compactNavigation) return this.renderCompactNavigation(host);
		if (this.editor.positioning === (section?.id || true)) return this.grid(host, rows, section);

		const implicit = (row) => row.x == null && row.y == null && !row.h && row.auto_height !== false;
		if (!rows.every(implicit)) return this.grid(host, rows, section);
		if (this.result.compact_cards && section?.columns === 1 && rows.every((row) => fitsContent(row))) {
			const column = element("div", "dinext-workspace-hub__cards");
			column.style.setProperty("--dinext-hub-card-columns", 1);
			host.append(column);
			for (const row of rows) this.flowTile(column, row);
			return;
		}
		if (!section && rows.every((row) => this.result.types[row.kind]?.native)) {
			const group = element("div", "row mx-n2");
			host.append(group);
			const positions = pack(rows);
			for (const row of rows) {
				const column = element("div", "p-2 col-sm-" + positions.get(row.id).w);
				group.append(column);
				this.flowTile(column, row);
			}
			return;
		}
		if (!section && rows.every((row) => row.kind === "section" || history.includes(row.kind))) {
			const group = element("div", "dx-grid dx-flow-sections");
			const pages = element("div", "dinext-workspace-hub__page-rows");
			host.append(group);
			for (const row of rows) {
				this.flowTile(history.includes(row.kind) ? pages : group, row);
			}
			if (pages.childElementCount) group.prepend(pages);
			return;
		}
		if (!section || !rows.every((row) => nav.includes(row.kind) && !row.w))
			return this.grid(host, rows, section);

		const cards = rows.filter((row) => row.kind === "navigation");
		if (cards.length) this.grid(host, cards, section, Math.min(section.columns || 4, cards.length), true);
		const personal = element("div", "dinext-workspace-hub__personal");
		const actions = element("div", "dinext-workspace-hub__create-buttons");
		const groups = element("div", "dinext-workspace-hub__lists");
		for (const row of rows) {
			if (row.kind !== "navigation") this.flowTile(row.kind === "create" ? actions : groups, row);
		}
		if (actions.childElementCount) personal.append(actions);
		if (groups.childElementCount) personal.append(groups);
		if (personal.childElementCount) host.append(personal);
	}

	flowTile(host, row) {
		const tile = element("div", "grid-stack-item dx-flow-tile dx-fit-mobile-height");
		tile.setAttribute("gs-id", row.id);
		tile.style.setProperty("--dx-span", row.w || 12);
		tile.classList.toggle("dx-fit-height", fitsContent(row));
		const content = element("div", "grid-stack-item-content");
		const body = element("div", "dx-body");
		content.append(body);
		tile.append(content);
		host.append(tile);
		if (this.editing) this.readingControls(tile, row);
		this.draw(body, row);
		const empty = !body.childElementCount;
		if (empty && !this.editing) tile.remove();
		if (this.editing && (empty || row.unavailable || row.disabled))
			tile.classList.add("dx-flow-placeholder");
	}

	watchCompactNavigation(rows) {
		const positions = this.project(this.gridPositions(rows, 12), rows, 12);
		const ordered = [...positions.values()].sort((a, b) => a.y - b.y || a.x - b.x);
		const leading = ordered.filter(({ y }) => y === ordered[0]?.y);
		const byId = new Map(rows.map((row) => [row.id, row]));
		const compact = this.result.mobile_navigation_columns && leading.length >= 2 &&
			leading.every(({ id }) => byId.get(id).kind === "navigation");
		// The regular viewer responds through GridStack and CSS. Keep its links focused.
		if (!compact && !(this.editing && this.result.mobile_fit_content)) return;
		const viewport = window.matchMedia(mobileQuery);
		if (compact && viewport.matches) this.compactNavigation = { byId, leading, ordered };
		const { editor, host } = this;
		const reflow = () => {
			if (host.hasAttribute("aria-busy")) return;
			if (editor.editing && Object.keys(editor.patch).length) editor.refresh().catch(console.error);
			else editor.render();
		};
		viewport.addEventListener("change", reflow);
		this.disposers.push(() => viewport.removeEventListener("change", reflow));
	}

	renderCompactNavigation(host) {
		const { byId, leading, ordered } = this.compactNavigation;
		const shortcuts = element("div", "dinext-workspace-hub__cards dx-mobile-shortcuts");
		shortcuts.style.setProperty(
			"--dinext-hub-card-columns",
			Math.min(this.result.mobile_navigation_columns, leading.length)
		);
		host.append(shortcuts);
		for (const { id, h } of leading) {
			const row = byId.get(id);
			const tile = element("div", "dx-compact-tile");
			if (row.auto_height === false) {
				tile.classList.add("dx-compact-fixed");
				tile.style.blockSize = `${h * cellHeight}px`;
			}
			shortcuts.append(tile);
			if (this.editing) tile.append(this.controls(row, false));
			this.draw(tile, row);
		}

		let y = 0;
		const remaining = ordered.slice(leading.length).map(({ id, h }) => {
			const row = { ...byId.get(id), x: 0, y, w: 1, h };
			y += h;
			return row;
		});
		if (remaining.length) this.grid(host, remaining, null, 1);
	}

	gridPositions(rows, columns) {
		return pack(
			rows.map((row) => {
				if (row.h || row.kind !== "section" || !fitsContent(row)) return row;
				const children = this.rows.filter((r) => r.parent === row.id);
				const inner = pack(children, row.columns || 12);
				const height = Math.max(0, ...[...inner.values()].map((item) => item.y + item.h));
				return { ...row, h: height + 2 };
			}),
			columns
		);
	}

	vacancies(rows) {
		const parent = rows[0]?.parent || null;
		return (this.result.vacancies || []).filter((slot) => slot.parent === parent);
	}

	project(positions, rows, columns, slots = this.vacancies(rows)) {
		if (!slots.length) return positions;
		return fillVacancies(positions, slots, new GridStack.Engine({ column: columns }), rows, {
			preserveGaps: !this.result.compact_default_gaps,
		});
	}

	gridMargin(container) {
		return parseFloat(getComputedStyle(container).columnGap) / 2;
	}

	grid(host, rows, section, columns = section?.columns || 12, automatic = false) {
		const mobileFit = this.result.mobile_fit_content && window.matchMedia(mobileQuery).matches;
		const movable = this.editing && !this.restrictions.lock_layout && !mobileFit;
		const container = element("div", "grid-stack dx-grid");
		container.classList.toggle("dx-auto-cards", automatic);
		const frame = section ? element("div", "dx-section-grid") : host;
		if (section) host.append(frame);
		frame.append(container);
		const grid = GridStack.init(
			{
				column: columns,
				cellHeight,
				margin: this.gridMargin(container),
				float: true,
				animate: false,
				rtl: getComputedStyle(container).direction === "rtl",
				staticGrid: !movable,
				handle: ".dx-move",
				alwaysShowResizeHandle: movable,
				columnOpts: {
					columnMax: columns,
					layout: "list",
					breakpointForWindow: automatic,
					breakpoints: automatic
						? [{ w: 480, c: 1 }, { w: 768, c: Math.min(columns, 2) }]
						: [{ w: 600, c: 1 }],
				},
			},
			container
		);
		this.disposers.push(() => grid.destroy(false));
		const positions = automatic
			? pack(rows.map((row) => ({ ...row, w: 1, h: 1 })), columns)
			: this.gridPositions(rows, columns);
		const slots = automatic ? [] : this.vacancies(rows);
		const visible = this.project(positions, rows, columns, slots);
		const contentTiles = new Map();
		const state = { columns, positions, rows, slots, contentTiles, nested: Boolean(section), automatic, folded: false };
		this.grids.set(grid, state);
		grid.batchUpdate();
		for (const row of rows) {
			const definition = this.byId.get(row.id);
			const contentHeight = !definition.unavailable && fitsContent(definition);
			const outer = element("div", "grid-stack-item");
			const content = element("div", "grid-stack-item-content");
			const body = element("div", "dx-body");
			outer.classList.toggle("dx-fit-height", contentHeight);
			outer.classList.toggle("dx-fit-mobile-height", !definition.unavailable && fitsContent(definition, true));
			outer.classList.toggle("dx-tile-editing", this.editing);
			if (movable && contentHeight) outer.setAttribute("gs-resize-handles", grid.opts.rtl ? "w" : "e");
			if (this.editing) outer.append(this.controls(row, movable));
			outer.append(content);
			content.append(body);
			container.append(outer);
			grid.makeWidget(outer, { ...visible.get(row.id) });
			this.draw(body, row);
			if (automatic || contentHeight) contentTiles.set(row.id, { outer, content, body, contentHeight });
		}
		grid.batchUpdate(false);
		if (contentTiles.size) {
			// Reserve only the top cell of a growing widget. Reuse pack so a shared
			// shortcut cannot reclaim a personal position when the feed changes height.
			if (!automatic && !slots.length) {
				state.positions = pack(rows.map((row) => contentTiles.has(row.id) ? { ...row, h: 1 } : row), columns);
			}
			const observe = new ResizeObserver(() => this.scheduleHeight(grid));
			observe.observe(container);
			for (const { body } of contentTiles.values()) {
				observe.observe(body);
				const label = body.querySelector(".dinext-workspace-hub__card-body");
				if (automatic && label) observe.observe(label);
			}
			this.disposers.push(() => observe.disconnect());
		}
		if (movable) {
			// A responsive projection has no writable desktop coordinates.
			const syncGestures = () => {
				const folded = grid.getColumn() !== columns;
				if (state.folded === folded) return;
				state.folded = folded;
				grid.enableMove(!folded, false);
				grid.enableResize(!folded, false);
				for (const handle of container.querySelectorAll(".dx-move")) {
					if (handle.closest(".grid-stack") === container) handle.hidden = folded;
				}
			};
			const viewport = new ResizeObserver(syncGestures);
			viewport.observe(container);
			if (automatic) viewport.observe(document.documentElement);
			syncGestures();
			this.disposers.push(() => viewport.disconnect());
			// GridStack dispatches nested drag and resize events on the root grid.
			if (!grid.parentGridNode) {
				grid.on("dragstart resizestart", (_event, el) => this.startGesture(el.gridstackNode.grid));
				grid.on("dragstop resizestop", (_event, el) => this.finishGesture(el.gridstackNode.grid));
			}
		}
	}

	readingControls(tile, row) {
		const controls = this.controls(row, false);
		tile.classList.add("dx-reading-tile");
		tile.append(controls);
		if (this.restrictions.lock_layout) return;
		const move = button("Move", null, "es-line-drag");
		move.classList.add("dx-move");
		move.onmousedown = (event) => this.positionReadingTile(row.id, event);
		move.onkeydown = (event) => {
			if (event.key.startsWith("Arrow")) this.positionReadingTile(row.id, event);
		};
		controls.prepend(move);
		const resize = element("div", "dx-reading-resize");
		resize.onmousedown = (event) => this.positionReadingTile(row.id, event, true);
		tile.append(resize);
	}

	positionReadingTile(id, event, resize = false) {
		if (event.type === "mousedown" && event.button !== 0) return;
		event.preventDefault();
		event.stopPropagation();
		const { editor } = this;
		editor.positioning = this.byId.get(id).parent || true;
		editor.render();
		const item = editor.view.root.querySelector(`[gs-id="${CSS.escape(id)}"]`);
		const handle = resize
			? item?.querySelector(":scope > .ui-resizable-se, :scope > .ui-resizable-w, :scope > .ui-resizable-e")
			: item?.querySelector(".dx-move");
		if (!handle) return;
		if (event.type === "keydown") {
			handle.focus();
			handle.dispatchEvent(new KeyboardEvent(event.type, { key: event.key, shiftKey: event.shiftKey, bubbles: true }));
		} else {
			handle.dispatchEvent(new MouseEvent(event.type, {
				bubbles: true, cancelable: true, button: event.button, buttons: event.buttons,
				clientX: event.clientX, clientY: event.clientY, view: window,
			}));
		}
	}

	scheduleHeight(grid) {
		if (grid) this.pendingHeights.add(grid);
		if (this.gesture || this.heightFrame != null || !this.pendingHeights.size) return;
		this.heightFrame = requestAnimationFrame(() => {
			this.heightFrame = null;
			if (this.gesture) return;
			const grids = [...this.pendingHeights].sort(
				(a, b) => Number(this.grids.get(b).nested) - Number(this.grids.get(a).nested)
			);
			this.pendingHeights.clear();
			for (const current of grids) this.resizeContent(current);
		});
	}

	resizeContent(grid) {
		const state = this.grids.get(grid);
		if (!grid.el?.isConnected || !grid.el.clientWidth || !state.contentTiles.size) return;
		if (this.result.mobile_fit_content && window.matchMedia(mobileQuery).matches) {
			// The phone layout uses natural row heights and theme spacing.
			state.lastFit = null;
			return;
		}
		if (state.automatic) {
			const gap = parseFloat(getComputedStyle(grid.el).columnGap);
			const items = Array.from(state.contentTiles, ([id, { body }]) => {
				const card = body.firstElementChild;
				const label = card.querySelector(".dinext-workspace-hub__card-body");
				if (!label) return { id, height: cellHeight };
				const css = getComputedStyle(card);
				const height = label.getBoundingClientRect().height + parseFloat(css.paddingBlockStart)
					+ parseFloat(css.paddingBlockEnd) + parseFloat(css.borderTopWidth) + parseFloat(css.borderBottomWidth);
				return { id, height };
			});
			const nodes = cardRows(items, grid.getColumn(), gap, cellHeight);
			const key = JSON.stringify(nodes);
			if (state.lastFit === key) return;
			state.lastFit = key;
			grid.load(nodes, false);
			return;
		}
		const gridCellHeight = grid.getCellHeight(true);
		let nodes = [...state.positions.values()].map((position) => {
			const tile = state.contentTiles.get(position.id);
			if (!tile?.body.clientWidth) return { ...position };
			const { outer, content, body } = tile;
			const style = getComputedStyle(content);
			const padding = parseFloat(style.paddingBlockStart) + parseFloat(style.paddingBlockEnd);
			const inset = outer.clientHeight - content.clientHeight + padding;
			const pixels = Math.max(body.scrollHeight, body.getBoundingClientRect().height);
			const h = Math.max(1, Math.ceil((pixels + inset) / gridCellHeight));
			return { ...position, h };
		});
		if (state.slots.length) {
			// Always start from the configured geometry. A shorter measured card
			// releases the rest of its original area as well as the filtered tiles.
			const released = [...state.slots];
			for (const node of nodes) {
				const original = state.positions.get(node.id);
				if (node.h < original.h)
					released.push({ x: node.x, y: node.y + node.h, w: node.w, h: original.h - node.h, measured: true });
			}
			stackGrowingRows(nodes);
			const measured = new Map(nodes.map((node) => [node.id, node]));
			nodes = [...this.project(measured, state.rows, state.columns, released).values()];
		}
		if (grid.getColumn() === 1 && state.columns > 1) {
			let y = 0;
			nodes.sort((a, b) => a.y - b.y || a.x - b.x);
			for (const node of nodes) {
				Object.assign(node, { x: 0, y, w: 1 });
				y += node.h;
			}
		} else if (!state.slots.length) {
			stackGrowingRows(nodes);
		}
		const key = JSON.stringify(nodes);
		if (state.lastFit === key) return;
		state.lastFit = key;
		grid.load(nodes, false);
	}

	startGesture(grid) {
		const before = new Map(grid.engine.nodes.map(({ id, x, y, w, h }) => [id, { x, y, w, h }]));
		this.gesture = { grid, before };
	}

	finishGesture(grid) {
		const gesture = this.gesture;
		delete this.gesture;
		if (gesture?.grid === grid) this.record(grid, gesture.before);
		this.scheduleHeight(this.grids.get(grid)?.contentTiles.size ? grid : undefined);
	}

	record(grid, before) {
		const state = this.grids.get(grid);
		const { columns, positions, contentTiles } = state;
		if (grid.getColumn() !== columns) return;
		for (const { id, x, y, w, h } of grid.engine.nodes) {
			const original = before.get(id);
			if (!original) continue;
			const diff = delta(original, { x, y, w, h });
			if (contentTiles.get(id)?.contentHeight) delete diff.h;
			if (Object.keys(diff).length) {
				if (state.automatic) {
					state.automatic = false;
					for (const [key, tile] of contentTiles) {
						positions.set(key, { id: key, ...before.get(key) });
						if (!tile.contentHeight) contentTiles.delete(key);
					}
				}
				if ("x" in diff || "y" in diff) Object.assign(diff, { x, y });
				this.editor.stage(id, diff);
				if (state.slots.length && "x" in diff) {
					// Keep an explicit gesture in the displayed grid on subsequent measurements.
					state.rows = state.rows.map((row) => row.id === id ? { ...row, positioned: true } : row);
				}
				positions.set(id, { ...positions.get(id), ...diff });
			}
		}
	}

	moveButton() {
		const move = button("Move", null, "es-line-drag");
		move.classList.add("dx-move");
		move.onkeydown = (event) => {
			if (!event.key.startsWith("Arrow")) return;
			event.preventDefault();
			const node = move.closest(".grid-stack-item").gridstackNode;
			const grid = node.grid;
			if (grid.getColumn() !== this.grids.get(grid).columns) return;
			const dx = Number(event.key === "ArrowRight") - Number(event.key === "ArrowLeft");
			const dy = Number(event.key === "ArrowDown") - Number(event.key === "ArrowUp");
			const { x, y, w, h } = node;
			const fit = this.grids.get(grid).contentTiles.get(node.id)?.contentHeight;
			const size = fit ? { w: w + dx } : { w: w + dx, h: h + dy };
			this.startGesture(grid);
			grid.update(node.el, event.shiftKey ? size : { x: x + dx, y: y + dy });
			this.finishGesture(grid);
		};
		return move;
	}

	controls(row, movable) {
		const section = row.kind === "section";
		const controls = element("div", section ? "dx-controls dx-section-controls" : "dx-controls");
		const { lock_layout, lock_add, lock_remove } = this.restrictions;
		const fixedSection = lock_layout && section;
		if (movable) controls.append(this.moveButton());
		const icon = !section && make_icon(row.icon);
		if (icon) {
			icon.classList.add("dx-controls-icon");
			icon.setAttribute("aria-hidden", "true");
			controls.append(icon);
		}
		const canAddKind = this.editor.canAddKind(row.kind);
		controls.append(
			element(
				"span",
				section && !row.unavailable && !row.disabled
					? "dx-controls-title sr-only"
					: "dx-controls-title ellipsis mr-auto",
				row.disabled ? __("Disabled") + " · " + __(row.title) : __(row.title)
			),
			button("Edit", () => this.editor.edit(row), "es-line-edit")
		);
		if (section && !fixedSection && !lock_add)
			controls.append(button("Add Widget", () => this.editor.catalog(row.id), "es-line-add"));
		if (!row.unavailable && !lock_add && !fixedSection && canAddKind)
			controls.append(
				button("Duplicate", () => this.editor.duplicate(row), "es-line-duplicate")
			);
		if (!row.unavailable && canAddKind && !catalogExcludedKinds.has(row.kind))
			controls.append(
				button("Save to Catalog", () => this.editor.savePreset(row), "es-line-star")
			);
		if (row.can_reset)
			controls.append(
				button("Reset Widget", () => this.editor.resetWidget(row), "es-line-reload")
			);
		if (!lock_remove && !fixedSection)
			controls.append(button("Remove", () => this.editor.remove(row), "es-line-delete"));
		return controls;
	}

	draw(host, row) {
		const { kind, data, title } = row;
		if (row.unavailable || row.disabled) {
			host.append(decorate(element("div", "dx-unavailable"), row));
			return;
		}
		if (nav.includes(kind)) {
			const node = navigation(row, this.result.landmarks);
			if (node) {
				if (data.edit_layout) {
					node.addEventListener("click", (event) => {
						event.stopPropagation();
						if (event.ctrlKey || event.metaKey || event.shiftKey || event.button === 1) return;
						if (data.edit_layout !== this.editor.name || !this.editor.open) return;
						event.preventDefault();
						if (!this.editing) this.editor.open(true, true);
					});
				}
				if (lists.includes(kind) || kind === "create") node.dataset.list = "";
				host.append(decorate(node, row));
			} else if (!host.closest(".dx-flow-tile") && (this.editing || !row.ref)) {
				host.append(decorate(element("div", "text-muted", __("No Data")), row));
			}
			return;
		}
		if (kind === "section") {
			const section = decorate(element("section", "dinext-workspace-hub__section"), row);
			if (row.spacing) section.dataset.spacing = row.spacing;
			section.dataset.dinextSection = data.section || title;
			const header = element("h3", "", title);
			section.append(header);
			mountWidgetHeading(header, make_icon(row.icon));
			if (row.description) section.append(element("p", "text-muted", row.description));
			host.append(section);
			this.renderGroup(
				section,
				this.rows.filter((r) => r.parent === row.id),
				row
			);
			return;
		}
		const body = decorate(element("div", "dx-content"), row);
		host.append(body);
		this.loading.push(this.load(body, row));
	}

	async load(body, row) {
		const waiting = skeleton();
		body.setAttribute("aria-busy", "true");
		body.replaceChildren(waiting);
		const disposers = [];
		this.disposers.push(() => disposers.splice(0).forEach((dispose) => dispose()));
		try {
			await this.mount(body, row, disposers);
			if (!body.isConnected) return;
			waiting.remove();
			body.classList.add("dx-loaded");
		} catch (error) {
			disposers.splice(0).forEach((dispose) => dispose());
			if (!body.isConnected) return;
			console.error(error);
			body.replaceChildren(
				element("p", "text-muted", __("Unable to load widget.")),
				button("Retry", () => this.load(body, row))
			);
		} finally {
			body.removeAttribute("aria-busy");
		}
	}

	async mount(body, row, disposers) {
		const { kind, data, title, icon, description } = row;
		if (kind === "spacer") return;
		const glyph = make_icon(icon);
		let heading, head;
		if (kind === "header" || kind === "paragraph") {
			const text = element(kind === "header" ? "h4" : "p", "");
			if (row.ref && !row.text && title === strip_html(data.text))
				text.innerHTML = data.text; // sanitized by the native adapter
			else text.textContent = row.text || title;
			body.append(text);
			if (kind === "header") heading = text;
			else if (glyph) {
				glyph.setAttribute("aria-hidden", "true");
				glyph.classList.add("mr-2");
				text.prepend(glyph);
			}
		} else if (this.result.types[kind]?.asset || dinext_common.dashboard.renderers.has(kind)) {
			const spec = this.result.types[kind];
			if (spec.asset) await frappe.require(spec.asset);
			if (!body.isConnected) return;
			const renderer = dinext_common.dashboard.renderers.get(kind);
			const instance = await renderer.mount(body, row);
			if (!body.isConnected) return instance?.destroy?.();
			await instance?.refresh?.(data);
			if (!body.isConnected) return instance?.destroy?.();
			heading = body.querySelector(
				":scope > :is([data-dashboard-title], h2, h3, h4), " +
					":scope > .widget > :is([data-dashboard-title], .widget-title), " +
					":scope > .widget > .widget-head .widget-title"
			);
			head = heading?.closest(".widget-head");
			const observer = new ResizeObserver(() =>
				instance?.resize?.(body.getBoundingClientRect())
			);
			observer.observe(body);
			disposers.push(() => {
				observer.disconnect();
				instance?.destroy?.();
			});
		} else {
			const options = {
				...data,
				name: row.id,
				label: frappe.utils.escape_html(title),
				container: $(body),
				widget_type: kind === "card" ? "links" : kind,
				options: { for_workspace: true },
			};
			if (kind === "chart") {
				this.settings ||= frappe.dashboard_utils.get_dashboard_settings();
				const settings = await this.settings;
				if (!body.isConnected) return;
				options.chart_settings =
					JSON.parse(settings?.chart_config || "{}")[data.chart_name] || {};
			}
			if (kind === "onboarding") options.steps = data.items;
			if (kind === "card")
				options.links = data.links.map((link) => ({
					...link,
					label: frappe.utils.escape_html(link.label),
				}));
			const instance = frappe.widget.make_widget(options);
			if (kind === "chart") {
				// Let CSS shorten the label while Desk keeps the full title in its tooltip.
				if (instance.set_chart_title) instance.set_chart_title = () => instance.set_title();
				const setActions = instance.set_chart_actions?.bind(instance);
				if (setActions && body.closest(".grid-stack-item-content")) {
					const toggle = () => instance.chart_actions?.find('[data-toggle="dropdown"]');
					const disposeMenu = () => toggle()?.dropdown("dispose");
					instance.set_chart_actions = (actions) => {
						disposeMenu();
						setActions(actions);
						// A compact tile can clip a menu attached to the scrolling header.
						toggle()?.dropdown({ boundary: "viewport", popperConfig: { positionFixed: true } });
					};
					disposers.push(disposeMenu);
				}
			}
			// The stock links widget builds routes only for DocType, Page and Report.
			if (kind === "card") {
				data.links.forEach((link, index) => {
					if (link.link_type === "URL" && link.url)
						instance.link_list[index].attr("href", link.url);
				});
			}
			disposers.push(() => instance?.dashboard_chart?.destroy?.());
			await waitForWidget(instance, kind, disposers);
			const label = instance.title_field?.[0];
			if (label?.textContent.trim()) {
				heading = label;
				head = instance.head?.[0];
			}
			if (kind === "number_card") {
				const { background_color, color } = instance.card_doc || {};
				if (background_color && CSS.supports("color", background_color))
					body.style.setProperty("--dx-number-background", background_color);
				if (color && CSS.supports("color", color))
					body.style.setProperty("--dx-number-color", color);
			}
		}
		if (!heading && glyph && kind !== "paragraph") {
			heading = element("h4", "widget-title", title);
			body.prepend(heading);
		}
		if (heading) {
			mountWidgetHeading(heading, glyph, head);
			if (head && this.editing) {
				const controls = body.closest(".grid-stack-item")?.querySelector(":scope > .dx-controls");
				if (controls) {
					controls.classList.add("dx-controls-in-heading");
					// Desk shortcuts navigate on clicks anywhere in the widget.
					controls.addEventListener("click", (event) => event.stopPropagation());
					controls.querySelector(".dx-controls-icon")?.remove();
					if (!row.disabled) controls.querySelector(".dx-controls-title").classList.add("sr-only");
					heading.parentElement.append(controls);
				}
			}
		}
		if (description) body.append(element("p", "text-muted small", description));
	}
}
