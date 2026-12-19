import { bindTour } from "./tour";
import { GridStack } from "gridstack";
import { pack, delta, catalogExcludedKinds } from "./layout.mjs";
import { make_icon, mountWidgetHeading, navigation, sectionAnchors, clear_tour_anchors } from "./navigation";

const nav = ["navigation", "create", "recent", "frequent", "assigned", "liked", "attention"];
const history = ["recent", "frequent"];
const lists = ["assigned", "liked", "attention"];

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
		this.rows = result.widgets;
		this.root = element("div", "dinext-workspace-hub");
		this.root.dataset.settingsName = editor.name;
		const top = this.rows.filter((row) => !row.parent);
		if (!editing && result.mobile_navigation_columns && host.classList.contains("dinext-dashboard"))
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
		clear_tour_anchors(this.root);
		this.disposers.reverse().forEach((dispose) => dispose());
		this.root.remove();
	}

	// In automatic mode sections use the original fluid card and list layout.
	renderGroup(host, rows, section) {
		if (!rows.length) return;
		if (!section && this.compactNavigation) return this.renderCompactNavigation(host);
		// Workspace columns wrap in document order and grow with their contents.
		// Switch to fixed cells only for editing or an explicitly positioned layout.
		if (
			!this.editing &&
			!section &&
			rows.every(
				(r) => this.result.types[r.kind]?.native && r.x == null && r.y == null && !r.h
			)
		) {
			const group = element("div", "row mx-n2");
			host.append(group);
			const positions = pack(rows);
			for (const row of rows) {
				const column = element("div", "p-2 col-sm-" + positions.get(row.id).w);
				group.append(column);
				this.draw(column, row);
			}
			return;
		}
		const automatic =
			!this.editing &&
			rows.every(
				(r) =>
					r.x == null &&
					r.y == null &&
					!r.h &&
					(section
						? nav.includes(r.kind) && !r.w
						: r.kind === "section" || history.includes(r.kind)) &&
					(!r.w || r.w === 12)
			);
		if (!automatic) {
			this.grid(host, rows, section);
			return;
		}
		if (!section) {
			const pages = element(
				"div",
				"dinext-workspace-hub__personal dinext-workspace-hub__pages"
			);
			const group = element("div", "dinext-workspace-hub__page-rows");
			pages.append(group);
			for (const row of rows) {
				if (history.includes(row.kind)) this.draw(group, row);
				else this.draw(host, row);
			}
			if (group.childElementCount) host.prepend(pages);
			return;
		}
		const cards = element("div", "dinext-workspace-hub__cards");
		const personal = element("div", "dinext-workspace-hub__personal");
		const actions = element("div", "dinext-workspace-hub__create-buttons");
		const groups = element("div", "dinext-workspace-hub__lists");
		for (const row of rows) {
			const target =
				row.kind === "navigation" ? cards : row.kind === "create" ? actions : groups;
			this.draw(target, row);
		}
		if (cards.childElementCount) {
			cards.style.setProperty(
				"--dinext-hub-card-columns",
				Math.min(section.columns || 4, cards.childElementCount)
			);
			host.append(cards);
		}
		if (actions.childElementCount) personal.append(actions);
		if (groups.childElementCount) personal.append(groups);
		if (personal.childElementCount) host.append(personal);
	}

	watchCompactNavigation(rows) {
		if (rows.length < 2) return;
		const positions = this.gridPositions(rows, 12);
		const ordered = [...positions.values()].sort((a, b) => a.y - b.y || a.x - b.x);
		const leading = ordered.filter(({ y }) => y === ordered[0].y);
		const byId = new Map(rows.map((row) => [row.id, row]));
		if (leading.length < 2 || leading.some(({ id }) => byId.get(id).kind !== "navigation")) return;

		const viewport = window.matchMedia("(max-width: 600px)");
		if (viewport.matches) this.compactNavigation = { byId, leading, ordered };
		const { editor, host } = this;
		const reflow = () => {
			if (!editor.editing && !host.hasAttribute("aria-busy")) editor.render();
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
		for (const { id } of leading) this.draw(shortcuts, byId.get(id));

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
				if (row.h || row.kind !== "section") return row;
				const children = this.rows.filter((r) => r.parent === row.id);
				const inner = pack(children, row.columns || 12);
				const height = Math.max(0, ...[...inner.values()].map((item) => item.y + item.h));
				return { ...row, h: height + (this.editing ? 5 : 2) };
			}),
			columns
		);
	}

	grid(host, rows, section, columns = section?.columns || 12) {
		const movable = this.editing && !this.restrictions.lock_layout;
		const container = element("div", "grid-stack dx-grid");
		host.append(container);
		const grid = GridStack.init(
			{
				column: columns,
				cellHeight: 32,
				margin: 6,
				float: true,
				animate: false,
				staticGrid: !movable,
				handle: ".dx-move",
				alwaysShowResizeHandle: movable,
				columnOpts: {
					columnMax: columns,
					layout: "list",
					breakpoints: [{ w: 600, c: 1 }],
				},
			},
			container
		);
		this.disposers.push(() => grid.destroy(false));
		const positions = this.gridPositions(rows, columns);
		grid.batchUpdate();
		for (const row of rows) {
			const outer = element("div", "grid-stack-item");
			const content = element("div", "grid-stack-item-content");
			const body = element("div", "dx-body");
			outer.append(content);
			content.append(body);
			container.append(outer);
			if (this.editing) body.append(this.controls(row));
			grid.makeWidget(outer, { ...positions.get(row.id) });
			this.draw(body, row);
		}
		grid.batchUpdate(false);
		if (movable) {
			this.grids.set(grid, { columns, positions });
			// GridStack dispatches nested drag and resize events on the root grid.
			if (!grid.parentGridNode) {
				grid.on("dragstop resizestop", (_event, el) => this.record(el.gridstackNode.grid));
			}
		}
	}

	record(grid) {
		const { columns, positions } = this.grids.get(grid);
		if (grid.getColumn() !== columns) return;
		for (const { id, x, y, w, h } of grid.engine.nodes) {
			const current = { x, y, w, h };
			const before = positions.get(id);
			if (!before) continue;
			const diff = delta(before, current);
			if (Object.keys(diff).length) {
				this.editor.stage(id, { ...diff, x, y });
				positions.set(id, current);
			}
		}
	}

	moveButton(row) {
		const move = button("Move", () => this.editor.edit(row), "es-line-drag");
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
			grid.update(
				node.el,
				event.shiftKey ? { w: w + dx, h: h + dy } : { x: x + dx, y: y + dy }
			);
			this.record(grid);
		};
		return move;
	}

	controls(row) {
		const controls = element("div", "dx-controls");
		const { lock_layout, lock_add, lock_remove } = this.restrictions;
		const fixedSection = lock_layout && row.kind === "section";
		if (!lock_layout) controls.append(this.moveButton(row));
		controls.append(
			element(
				"span",
				"ellipsis mr-auto",
				row.disabled ? __("Disabled") + " · " + row.title : row.title
			),
			button("Edit", () => this.editor.edit(row), "es-line-edit")
		);
		if (!lock_add && !fixedSection)
			controls.append(
				button("Duplicate", () => this.editor.duplicate(row), "es-line-duplicate")
			);
		if (!catalogExcludedKinds.has(row.kind))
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
			} else if (this.editing || !row.ref) {
				host.append(decorate(element("div", "text-muted", __("No Data")), row));
			}
			return;
		}
		if (kind === "section") {
			const section = decorate(element("section", "dinext-workspace-hub__section"), row);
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
			if (this.editing && !this.restrictions.lock_add && !this.restrictions.lock_layout)
				section.append(button("Add Widget", () => this.editor.catalog(row.id)));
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
		if (heading) mountWidgetHeading(heading, glyph, head);
		if (description) body.append(element("p", "text-muted small", description));
	}
}
