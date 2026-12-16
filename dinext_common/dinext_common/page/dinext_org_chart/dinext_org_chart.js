frappe.pages["dinext-org-chart"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Organization Chart"),
		single_column: true,
	});
	wrapper.organizationChart = new OrganizationChart(page, wrapper);
};

frappe.pages["dinext-org-chart"].on_page_show = function (wrapper) {
	wrapper.organizationChart?.show();
};

const ORG_CHART_API = "dinext_common.organization_chart.";
const ORG_SERIES = "organization";
const ORG_NODE_TYPES = ["company", "branch", "department", "employee"];
const ORG_CARD = { width: 188, height: 66 };
const ORG_MIN_ZOOM = 0.03;
const ORG_MAX_ZOOM = 2.5;
const ORG_ICONS = {
	in: "path://M6 1a5 5 0 1 0 0 10a5 5 0 1 0 0-10M10 10l5 5M3 6h6M6 3v6",
	out: "path://M6 1a5 5 0 1 0 0 10a5 5 0 1 0 0-10M10 10l5 5M3 6h6",
	fit: "path://M1 5V1h4M11 1h4v4M15 11v4h-4M5 15H1v-4",
	width: "path://M1.5 3v10M14.5 3v10M4 8h8M6.5 5.5 4 8l2.5 2.5M9.5 5.5 12 8l-2.5 2.5",
	height: "path://M3 1.5h10M3 14.5h10M8 4v8M5.5 6.5 8 4l2.5 2.5M5.5 9.5 8 12l2.5-2.5",
	expand: "path://M3 6.5 8 1.5l5 5M3 9.5l5 5 5-5",
	collapse: "path://M3 1.5l5 5 5-5M3 14.5l5-5 5 5",
	vertical: "path://M3 2h10M8 2v10.5M4 9l4 4 4-4",
	horizontal: "path://M2 3v10M2 8h10.5M9 4l4 4-4 4",
};

function org_element(parent, tag, classes, content) {
	const node = document.createElement(tag);
	node.className = classes;
	if (content) node.textContent = content;
	parent.appendChild(node);
	return node;
}

function org_json(value, fallback) {
	if (!value) return fallback;
	if (typeof value === "object") return value;
	try {
		return JSON.parse(value);
	} catch {
		return fallback;
	}
}

function org_get(method, args) {
	return frappe.call({ method: ORG_CHART_API + method, type: "GET", args }).then((response) => response.message);
}

class OrganizationChart {
	constructor(page, wrapper) {
		this.page = page;
		this.wrapper = wrapper;
		this.roots = [];
		this.expanded = new Set();
		this.avatars = new Map();
		this.filters = {};
		this.orientation = "vertical";
		this.request = 0;
		this.detailRequest = 0;
		this.onChange = frappe.utils.debounce(() => this.load(), 180);
		this.makeLayout();
		this.makeFilters();

		this.ready = new Promise((resolve) => {
			frappe.require("/assets/dinext_common/js/charts/dinext-charts-core.js", resolve);
		}).then(() => DinextCharts.load()).then(() => this.mount());
	}

	makeLayout() {
		this.root = org_element(this.page.main[0], "section", "dinext-org-chart");
		this.canvas = org_element(this.root, "div", "dinext-org-chart__canvas");
		this.canvas.setAttribute("aria-label", __("Organization Chart"));
		this.canvas.tabIndex = 0;
		this.message = org_element(this.root, "div", "dinext-org-chart__message");
		this.message.setAttribute("role", "status");
		this.details = org_element(this.root, "aside", "dinext-org-chart__details");
		this.details.hidden = true;

		this.page.add_menu_item(__("Copy Chart Link"), () => this.copyLink());
		if (frappe.user.has_role("System Manager")) {
			this.page.add_menu_item(__("Organization Chart Settings"), () => {
				frappe.set_route("Form", "Dinext Organization Chart Settings");
			});
		}
	}

	makeFilters() {
		const labels = {
			company: __("Company"), branch: __("Branch"), department: __("Department"),
			designation: __("Designation"), employee: __("Employee"),
		};
		for (const [field, label] of Object.entries(labels)) {
			this.filters[field] = this.page.add_field({
				fieldname: field,
				label,
				placeholder: label,
				fieldtype: "MultiSelectList",
				get_data: (query) => this.filterOptions(field, query),
				change: () => { if (!this.settingRoute) this.onChange(); },
			});
			const control = this.filters[field];
			this.labelFilter(control, label);
			const updateStatus = control.update_status.bind(control);
			control.update_status = () => {
				const values = control.get_value();
				if (values.length === 1 && !control._options.some((option) => option.value === values[0])) {
					control.set_status(frappe.utils.escape_html(__("Selection from Link")));
				} else {
					updateStatus();
				}
			};
		}
		this.levels = this.page.add_field({
			fieldname: "node_types",
			label: __("Chart Levels"),
			placeholder: __("Chart Levels"),
			fieldtype: "MultiSelectList",
			get_data: () => ORG_NODE_TYPES.map((key) => ({ value: key, label: labels[key], description: "" })),
			change: () => { if (!this.settingRoute) this.onChange(); },
		});
		this.labelFilter(this.levels, __("Chart Levels"));
		this.page.page_form.addClass("dinext-org-chart-filters");
	}

	labelFilter(control, label) {
		const id = "org-chart-filter-" + control.df.fieldname;
		const caption = document.createElement("div");
		caption.id = id;
		caption.className = "dinext-org-chart-filter-label text-muted";
		caption.textContent = label;
		$(control.wrapper).prepend(caption);
		control.$list_wrapper.find("[data-toggle=dropdown], input").attr("aria-labelledby", id);
	}

	filterValues() {
		return Object.fromEntries(Object.entries(this.filters).map(([key, field]) => [key, [...field.get_value()]]));
	}

	async filterOptions(field, query) {
		try {
			const options = await org_get("get_filter_options", {
				field, query, filters: this.routeFilters || this.filterValues(),
			});
			return (options || []).map((option) => ({
				value: option.value,
				label: frappe.utils.escape_html(option.label),
				description: frappe.utils.escape_html(option.description),
			}));
		} catch {
			return [];
		}
	}

	async show() {
		const route = frappe.route_options || {};
		frappe.route_options = null;
		this.settingRoute = true;
		const filters = org_json(route.filters, {});
		const levels = org_json(route.node_types, ORG_NODE_TYPES);
		this.focus = org_json(route.focus_departments, []);
		if (route.orientation) this.orientation = route.orientation === "horizontal" ? "horizontal" : "vertical";
		this.routeFilters = Object.fromEntries(Object.keys(this.filters).map((key) => [
			key, Array.isArray(filters?.[key]) ? filters[key].filter((value) => typeof value === "string") : [],
		]));
		await Promise.all(Object.entries(this.filters).map(async ([key, field]) => {
			if (this.routeFilters[key].length) await field.set_options();
			await field.set_value(this.routeFilters[key]);
		}));
		this.routeFilters = null;
		await this.levels.set_options();
		await this.levels.set_value(Array.isArray(levels) ? levels.filter((key) => ORG_NODE_TYPES.includes(key)) : ORG_NODE_TYPES);
		this.settingRoute = false;
		await this.load();
	}

	mount() {
		this.chart = DinextCharts.mount(this.canvas, {});
		this.textContext = document.createElement("canvas").getContext("2d");
		this.chartWidth = this.canvas.clientWidth;
		this.resizeObserver = new ResizeObserver(() => {
			const width = this.canvas.clientWidth;
			if (!width || this.chart.isDisposed()) return;
			const changed = Math.abs(this.chartWidth - width) > 80;
			this.chartWidth = width;
			this.chart.resize();
			if (this.roots.length) this.render(changed ? "both" : null);
		});
		this.resizeObserver.observe(this.canvas);
		this.chart.on("click", (event) => {
			if (event.data?.toggle) this.toggleBranch(event.data.toggle);
			else if (event.data?.key) this.selectEmployee(event.data.key);
		});
		this.chart.on("graphroam", () => {
			if (!this.resizeLabels) this.resizeLabels = requestAnimationFrame(() => {
				this.resizeLabels = null;
				if (!this.chart.isDisposed()) this.rescaleLabels();
			});
		});
		this.canvas.addEventListener("keydown", (event) => {
			if (event.key === "+" || event.key === "=") this.stepZoom(1.25);
			else if (event.key === "-") this.stepZoom(0.8);
			else if (event.key === "Home") this.render("both");
			else return;
			event.preventDefault();
		});
		this.themeObserver = new MutationObserver(() => {
			if (this.wrapper.isConnected === false) {
				this.themeObserver.disconnect();
				this.resizeObserver.disconnect();
				DinextCharts.dispose(this.canvas);
			} else if (this.canvas.offsetWidth && this.roots.length) {
				this.render();
			}
		});
		this.themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
	}

	async load() {
		const request = ++this.request;
		const filters = this.filterValues();
		const nodeTypes = this.levels.get_value();
		this.clearDetails();
		this.setMessage(__("Loading..."));
		try {
			await this.ready;
			const result = await org_get("get_chart", {
				filters,
				node_types: nodeTypes,
				focus_departments: this.focus || [],
			});
			if (request !== this.request) return;
			this.roots = result.roots;
			this.expanded.clear();
			this.walk((node) => {
				if (node.type === "company" || node.type === "branch" ||
					Object.values(filters).some((values) => values.length)) this.expanded.add(node.id);
			});
			for (const path of result.focus_paths) path.forEach((id) => this.expanded.add(id));
			this.setMessage(nodeTypes.length ? (this.roots.length ? "" : __("No matching records"))
				: __("Select at least one chart level"));
			this.render("both");
		} catch {
			if (request !== this.request) return;
			this.roots = [];
			this.chart?.clear();
			this.setMessage(__("Unable to load the organization chart."));
		}
	}

	setMessage(message) {
		this.message.hidden = !message;
		this.message.textContent = message;
	}

	copyLink() {
		const url = new URL("/app/dinext-org-chart", location.origin);
		const filters = Object.fromEntries(Object.entries(this.filterValues()).filter(([, values]) => values.length));
		url.searchParams.set("filters", JSON.stringify(filters));
		url.searchParams.set("node_types", JSON.stringify(this.levels.get_value()));
		if (this.focus?.length) url.searchParams.set("focus_departments", JSON.stringify(this.focus));
		url.searchParams.set("orientation", this.orientation);
		frappe.utils.copy_to_clipboard(url.href);
	}

	walk(fn) {
		const visit = (node) => {
			fn(node);
			(node.children || []).forEach(visit);
		};
		this.roots.forEach(visit);
	}

	toggleBranch(id) {
		const entry = this.layout?.positions[id];
		const anchor = entry && this.chart.convertToPixel({ seriesId: ORG_SERIES }, [entry.x, entry.y]);
		if (this.expanded.has(id)) this.expanded.delete(id);
		else this.expanded.add(id);
		this.render(null, anchor && { id, pixel: anchor });
	}

	toggleAll(expand) {
		this.expanded.clear();
		if (expand) this.walk((node) => { if (node.children?.length) this.expanded.add(node.id); });
		this.render("both");
	}

	clearDetails() {
		this.detailRequest++;
		this.selected = null;
		this.reporting = [];
		this.details.hidden = true;
		this.details.replaceChildren();
	}

	async selectEmployee(key) {
		const request = ++this.detailRequest;
		try {
			const result = await org_get("get_employee_context", { employee: key });
			if (request !== this.detailRequest) return;
			this.selected = result.person.key;
			this.reporting = [result.person, ...result.managers].map((person) => "employee:" + person.key);
			this.showDetails(result);
			this.render();
		} catch {
			if (request !== this.detailRequest) return;
			this.clearDetails();
			this.render();
		}
	}

	showDetails({ person, path, managers, reports }) {
		this.details.hidden = false;
		this.details.replaceChildren();
		const close = org_element(this.details, "button", "btn btn-default btn-sm dinext-org-chart__close", "×");
		close.type = "button";
		close.setAttribute("aria-label", __("Close"));
		close.addEventListener("click", () => { this.clearDetails(); this.render(); });
		org_element(this.details, "h4", "dinext-org-chart__person", person.name);
		org_element(this.details, "p", "text-muted", person.title);
		org_element(this.details, "p", "text-muted", path.join(" · "));
		if (person.level != null) org_element(this.details, "p", "", __("Reporting Level: {0}", [person.level]));
		const link = org_element(this.details, "a", "btn btn-default btn-sm", __("Open Employee Card"));
		link.href = person.route;
		for (const [label, people] of [[__("Management Chain"), managers], [__("Direct Reports"), reports]]) {
			if (!people.length) continue;
			org_element(this.details, "h5", "dinext-org-chart__relation", label);
			for (const member of people) {
				const button = org_element(this.details, "button", "btn btn-default btn-sm dinext-org-chart__relative", member.name);
				button.type = "button";
				button.addEventListener("click", () => this.selectEmployee(member.key));
			}
		}
	}

	colors() {
		const css = getComputedStyle(this.root);
		const token = (name) => css.getPropertyValue("--" + name).trim();
		return {
			text: token("text-color"), muted: token("text-muted"), background: token("bg-color"),
			card: token("card-bg"), border: token("border-color"), connector: token("gray-500"),
			active: token("primary-color"), subtle: token("subtle-fg"), highlight: token("indicator-dot-blue") || token("blue-500"),
		};
	}

	avatar(photo) {
		if (!photo) return null;
		if (!this.avatars.has(photo)) {
			const image = new Image();
			this.avatars.set(photo, null);
			image.onload = () => {
				this.avatars.set(photo, image);
				if (this.canvas.offsetWidth) this.rescaleLabels();
			};
			image.src = photo;
		}
		return this.avatars.get(photo);
	}

	fitLabel(value, width, size, weight = 400) {
		const label = this.labelText(value);
		const ctx = this.textContext;
		if (!ctx) return label;
		ctx.font = weight + " " + size + "px " + getComputedStyle(this.root).fontFamily;
		if (ctx.measureText(label).width <= width) return label;

		const characters = Array.from(label);
		let low = 0, high = characters.length;
		while (high - low > 1) {
			const mid = (high + low) >> 1;
			if (ctx.measureText(characters.slice(0, mid).join("") + "…").width <= width) low = mid;
			else high = mid;
		}
		return characters.slice(0, low).join("") + "…";
	}

	labelText(value) {
		return String(value || "").replace(/[{}|\r\n]/g, " ");
	}

	makeModel(colors) {
		const vertical = this.orientation === "vertical";
		const { width, height } = ORG_CARD;
		const pitch = vertical ? width + 24 : height + 18;
		const step = vertical ? height + 82 : width + 70;
		let slot = 0;
		const positions = Object.create(null);
		const items = [];
		const links = [];
		const reporting = new Set(this.reporting || []);
		const place = (node, depth) => {
			const rendered = this.expanded.has(node.id) ? (node.children || []) : [];
			const places = rendered.map((child) => place(child, depth + 1));
			const cross = places.length ? (places[0] + places[places.length - 1]) / 2 : slot++ * pitch;
			const [x, y] = vertical ? [cross, depth * step] : [depth * step, cross];
			positions[node.id] = { x, y, node };
			const active = reporting.has(node.id);
			const employee = node.type === "employee";
			const label = ["{name|" + this.fitLabel(node.name, employee ? 142 : 165, 12, 600) + "}"];
			const image = node.photo ? "photo" + items.length : null;
			const initials = (node.name || "").trim().split(/\s+/).slice(0, 2).map((part) => part[0] || "").join("");
			if (employee) {
				label[0] = "{" + (image || "initials") + "|" + this.labelText(initials) + "} " + label[0];
				if (node.title) label.push("{description|" + this.fitLabel(node.title, 157, 11) + "}");
				if (node.level != null) label.push("{description|" + __("Reporting Level: {0}", [node.level]) + "}");
			}
			items.push({
				id: node.id, key: node.key, x, y, symbol: "roundRect", symbolSize: [width, height],
				name: node.name, title: node.title, photo: node.photo, image, label: { formatter: label.join("\n") },
				itemStyle: { color: colors.card, borderColor: active ? colors.highlight : colors.border, borderWidth: active ? 2 : 1 },
			});

			if (node.children?.length) {
				const toggle = "toggle:" + node.id;
				const togglePosition = vertical ? [x, y + height / 2 + 14] : [x + width / 2 + 14, y];
				items.push({
					id: toggle, toggle: node.id, x: togglePosition[0], y: togglePosition[1], symbol: "circle", symbolSize: 18,
					label: { formatter: this.expanded.has(node.id) ? "−" : "+" },
					itemStyle: { color: colors.subtle, borderColor: colors.border, borderWidth: 1 },
				});
				links.push({ source: node.id, target: toggle });
				rendered.forEach((child) => links.push({ source: toggle, target: child.id }));
			}
			return cross;
		};
		this.roots.forEach((root) => { place(root, 0); slot += 0.4; });

		for (let i = 1; i < (this.reporting || []).length; i++) {
			const source = this.reporting[i - 1], target = this.reporting[i];
			if (positions[source] && positions[target]) links.push({
				source, target, lineStyle: { type: "dashed", color: colors.highlight, width: 2, curveness: 0.15 },
			});
		}
		const placed = Object.values(positions);
		const x0 = Math.min(...placed.map((item) => item.x)) - width / 2 - 20;
		const y0 = Math.min(...placed.map((item) => item.y)) - height / 2 - 20;
		const x1 = Math.max(...placed.map((item) => item.x)) + width / 2 + 28;
		const y1 = Math.max(...placed.map((item) => item.y)) + height / 2 + 28;
		for (const [i, x, y] of [[0, x0, y0], [1, x1, y1]]) {
			items.push({ id: "bounds:" + i, x, y, symbol: "none", symbolSize: 0, label: { show: false } });
		}
		return { items, links, positions, x0, y0, x1, y1 };
	}

	labelOption(zoom, colors) {
		const type = (fontSize, opts) => ({
			fontSize: fontSize * zoom, lineHeight: 17 * zoom, color: colors.text, ...opts,
		});
		const photo = (backgroundColor) => ({
			width: 17 * zoom, height: 17 * zoom, borderRadius: 8 * zoom,
			align: "center", color: colors.text, fontSize: 9 * zoom, backgroundColor,
		});
		const rich = {
			name: type(12, { fontWeight: 600 }),
			description: type(11, { width: 158 * zoom, color: colors.muted, overflow: "truncate" }),
			initials: photo(colors.subtle),
		};
		for (const { image, photo: url } of this.layout.items) {
			if (!image) continue;
			const loaded = this.avatar(url);
			rich[image] = photo(loaded ? { image: loaded } : colors.subtle);
			if (loaded) rich[image].color = "transparent";
		}
		return { show: zoom > 0.14, color: colors.text, fontSize: 15 * zoom, fontFamily: getComputedStyle(this.root).fontFamily, rich };
	}

	camera() {
		const series = this.chart.getModel()?.getSeriesByIndex(0);
		const coord = series?.coordinateSystem;
		return coord && { center: coord.getCenter(), zoom: coord.getZoom() };
	}

	rescaleLabels() {
		if (!this.layout || !this.roots.length || !this.chart) return;
		const camera = this.camera();
		if (camera) this.chart.setOption({ series: [{ id: ORG_SERIES, label: this.labelOption(camera.zoom, this.colors()) }] });
	}

	stepZoom(factor) {
		const camera = this.camera();
		if (!camera) return;
		const zoom = Math.min(ORG_MAX_ZOOM, Math.max(ORG_MIN_ZOOM, camera.zoom * factor));
		this.chart.setOption({ series: [{
			id: ORG_SERIES, center: camera.center, zoom, label: this.labelOption(zoom, this.colors()),
		}] });
	}

	toolbox(colors) {
		const action = (title, icon, onclick) => ({ show: true, title, icon: ORG_ICONS[icon], onclick });
		return {
			show: true, right: 10, top: 12, itemSize: 15, itemGap: 9, showTitle: false,
			iconStyle: { borderColor: colors.muted, borderWidth: 1.3 },
			tooltip: { show: true, formatter: (param) => param.title },
			feature: {
				myZoomIn: action(__("Zoom In"), "in", () => this.stepZoom(1.25)),
				myZoomOut: action(__("Zoom Out"), "out", () => this.stepZoom(0.8)),
				myFit: action(__("Fit to Screen"), "fit", () => this.render("both")),
				myFitWidth: action(__("Fit to Width"), "width", () => this.render("width")),
				myFitHeight: action(__("Fit to Height"), "height", () => this.render("height")),
				myExpandAll: action(__("Expand All"), "expand", () => this.toggleAll(true)),
				myCollapseAll: action(__("Collapse All"), "collapse", () => this.toggleAll(false)),
				myVertical: action(__("Top to Bottom"), "vertical", () => { this.orientation = "vertical"; this.render("both"); }),
				myHorizontal: action(__("Left to Right"), "horizontal", () => { this.orientation = "horizontal"; this.render("both"); }),
				saveAsImage: {
					title: __("Save as Image"), name: __("Organization Chart"), type: "png", pixelRatio: 2,
					backgroundColor: colors.background, excludeComponents: ["toolbox", "thumbnail"],
				},
			},
		};
	}

	render(fit, anchor) {
		if (!this.chart || this.chart.isDisposed()) return;
		if (!this.roots.length) {
			this.layout = null;
			this.chart.clear();
			return;
		}
		const camera = this.camera();
		const colors = this.colors();
		this.layout = this.makeModel(colors);
		const { x0, y0, x1, y1 } = this.layout;
		const graphWidth = x1 - x0, graphHeight = y1 - y0;
		const width = this.chart.getWidth(), height = this.chart.getHeight();
		const freeWidth = Math.max(64, width - 24);
		const freeHeight = Math.max(64, height - 58);
		let zoom = camera?.zoom || 1;
		let center = camera?.center || [(x0 + x1) / 2, (y0 + y1) / 2];
		if (fit || !camera) {
			const zx = freeWidth / graphWidth, zy = freeHeight / graphHeight;
			zoom = Math.max(ORG_MIN_ZOOM, Math.min(ORG_MAX_ZOOM, fit === "width" ? zx :
				fit === "height" ? zy : Math.min(zx, zy, 1)));
			center = [
				x0 + Math.min(graphWidth, freeWidth / zoom) / 2,
				y0 + Math.min(graphHeight, freeHeight / zoom) / 2 - 15 / zoom,
			];
		} else if (anchor && this.layout.positions[anchor.id]) {
			const { x, y } = this.layout.positions[anchor.id];
			center = [x + (width / 2 - anchor.pixel[0]) / zoom, y + (height / 2 - anchor.pixel[1]) / zoom];
		}
		this.chart.setOption({
			animation: false,
			aria: { enabled: true },
			backgroundColor: colors.background,
			tooltip: {
				trigger: "item", renderMode: "richText", confine: true,
				backgroundColor: colors.card, borderColor: colors.border, textStyle: { color: colors.text },
				formatter: (event) => [event.data?.name, event.data?.title].filter(Boolean).map((part) => this.labelText(part)).join("\n"),
			},
			toolbox: this.toolbox(colors),
			thumbnail: {
				show: true, seriesId: ORG_SERIES, bottom: width < 500 ? 56 : 12, right: 12,
				width: width < 500 ? 84 : 148, height: width < 500 ? 58 : 102,
				itemStyle: { color: colors.background, borderColor: colors.border, borderWidth: 1 },
				windowStyle: { color: colors.muted, borderColor: colors.muted, opacity: 0.23 },
			},
			series: [{
				id: ORG_SERIES, type: "graph", layout: "none", roam: true, roamTrigger: "global", nodeScaleRatio: 1,
				scaleLimit: { min: ORG_MIN_ZOOM, max: ORG_MAX_ZOOM },
				left: "center", top: "middle", width: graphWidth, height: graphHeight,
				zoom, center, label: this.labelOption(zoom, colors), emphasis: { disabled: true },
				lineStyle: { color: colors.connector, width: 1.25, opacity: 0.85 },
				data: this.layout.items, links: this.layout.links,
			}],
		}, { notMerge: true });
	}
}
