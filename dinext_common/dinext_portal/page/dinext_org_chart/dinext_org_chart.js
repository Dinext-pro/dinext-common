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

const ORG_CHART_API = "dinext_common.portal.organization_chart.";
const ORG_SERIES = "organization";
const ORG_NODE_TYPES = ["company", "branch", "department", "employee"];
const ORG_CARD = { width: 216, groupHeight: 58, employeeHeight: 96, headingHeight: 36, padding: 12 };
const ORG_COUNTER = { icon: 14, font: 12, height: 16, top: 4, space: 3, gap: 10 };
const ORG_FOOTER = ORG_COUNTER.height + ORG_COUNTER.top;
const ORG_PORTRAIT_SIZE = 64;
const ORG_ICON_SIZE = 24;
const ORG_TOGGLE_SIZE = 18;
const ORG_TOGGLE_OFFSET = 14;
const ORG_READABLE_ZOOM = 32 / ORG_PORTRAIT_SIZE;
const ORG_NODE_ICONS = { company: "icon-organization", branch: "icon-branch", department: "icon-users" };
const ORG_METRICS = [
	{ field: "branches", icon: "icon-branch", label: "Branches" },
	{ field: "departments", icon: "icon-users", label: "Departments" },
	{ field: "employees", icon: "es-solid-user", label: "Employees" },
	{ field: "reports", icon: "es-solid-user", label: "Subordinates" },
];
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

function org_icon_image(icon, color) {
	const symbol = document.getElementById(icon);
	if (!symbol) return null;
	const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	svg.setAttribute("viewBox", symbol.getAttribute("viewBox"));
	svg.setAttribute("width", ORG_ICON_SIZE);
	svg.setAttribute("height", ORG_ICON_SIZE);
	svg.setAttribute("fill", "none");
	svg.style.setProperty("--icon-stroke", color);
	for (const child of symbol.children) svg.appendChild(child.cloneNode(true));
	return "data:image/svg+xml," + encodeURIComponent(new XMLSerializer().serializeToString(svg));
}

class OrganizationChartConnections {
	constructor() {
		this.points = new Map();
		this.links = [];
	}

	point([x, y]) {
		const id = "point:" + x + "," + y;
		if (!this.points.has(id)) {
			this.points.set(id, { id, x, y, symbol: "none", symbolSize: 0, label: { show: false } });
		}
		return id;
	}

	segment(start, end, style, curveness = 0, arrow = false) {
		if (start[0] === end[0] && start[1] === end[1]) return;
		const link = {
			source: this.point(start),
			target: this.point(end),
			lineStyle: { ...style, curveness },
		};
		if (arrow) {
			link.symbol = ["none", "arrow"];
			link.symbolSize = [0, 7];
		}
		this.links.push(link);
	}

	path(points, { style, arrow = false } = {}) {
		const vertices = points.filter((point, index) => {
			const previous = points[index - 1];
			return !previous || point[0] !== previous[0] || point[1] !== previous[1];
		});
		let start = vertices[0];
		for (let index = 1; index < vertices.length - 1; index += 1) {
			const [previous, corner, next] = vertices.slice(index - 1, index + 2);
			const [ax, ay] = corner.map((value, axis) => Math.sign(value - previous[axis]));
			const [bx, by] = next.map((value, axis) => Math.sign(value - corner[axis]));
			const turn = ax * by - ay * bx;
			if (!turn) continue;
			const radius = Math.min(8, Math.hypot(corner[0] - previous[0], corner[1] - previous[1]) / 2,
				Math.hypot(next[0] - corner[0], next[1] - corner[1]) / 2);
			const before = [corner[0] - ax * radius, corner[1] - ay * radius];
			const after = [corner[0] + bx * radius, corner[1] + by * radius];
			this.segment(start, before, style);
			// For equal offsets on a right angle, ECharts puts the quadratic control at the corner.
			this.segment(before, after, style, turn / 2);
			start = after;
		}
		this.segment(start, vertices[vertices.length - 1], style, 0, arrow);
	}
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
			company: __("Company"), branch: __("Branch"), department: __("Department", null, "Organization Chart"),
			designation: __("Designation", null, "Organization Chart"), employee: __("Employee"),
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
			if (this.roots.length) this.render(changed ? "readable" : null);
		});
		this.resizeObserver.observe(this.canvas);
		this.chart.on("click", ({ data }) => {
			const employee = data?.key || data?.portraitFor || data?.headFor;
			if (data?.toggle) this.toggleBranch(data.toggle);
			else if (employee) this.selectEmployee(employee);
		});
		this.chart.on("graphroam", () => this.scheduleLabels());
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
			const expandTeams = nodeTypes.includes("employee") && !nodeTypes.includes("department");
			const filtered = Object.values(filters).some((values) => values.length);
			this.walk((node) => {
				if (node.head_key) {
					const index = node.children.findIndex((child) => child.key === node.head_key);
					if (index >= 0) node.head = node.children.splice(index, 1)[0];
				}
				if (node.children?.length && (node.type === "company" || node.type === "branch" || expandTeams || filtered)) {
					this.expanded.add(node.id);
				}
			});
			for (const path of result.focus_paths) path.forEach((id) => this.expanded.add(id));
			this.setMessage(nodeTypes.length ? (this.roots.length ? "" : __("No matching records"))
				: __("Select at least one chart level"));
			this.render("readable");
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
			this.revealReportingChain();
			this.showDetails(result);
			this.render();
		} catch {
			if (request !== this.detailRequest) return;
			this.clearDetails();
			this.render();
		}
	}

	revealReportingChain() {
		const ids = new Set(this.reporting);
		const reveal = (node) => {
			let found = ids.has(node.id) || ids.has(node.head?.id);
			for (const child of node.children || []) {
				if (reveal(child)) {
					this.expanded.add(node.id);
					found = true;
				}
			}
			return found;
		};
		this.roots.forEach(reveal);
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
			icon: token("icon-stroke") || token("text-muted"), subtle: token("subtle-fg"), highlight: token("indicator-dot-blue") || token("blue-500"),
		};
	}

	scheduleLabels() {
		if (this.resizeLabels) return;
		this.resizeLabels = requestAnimationFrame(() => {
			this.resizeLabels = null;
			if (this.canvas.offsetWidth && !this.chart.isDisposed()) this.rescaleLabels();
		});
	}

	avatar(photo) {
		if (!photo) return null;
		if (!this.avatars.has(photo)) {
			const image = new Image();
			this.avatars.set(photo, null);
			image.onload = () => {
				const cropped = document.createElement("canvas");
				const size = ORG_PORTRAIT_SIZE * 2;
				cropped.width = cropped.height = size;
				const context = cropped.getContext("2d");
				if (!context) return;
				const side = Math.min(image.naturalWidth, image.naturalHeight);
				if (!side) return;
				context.beginPath();
				context.arc(size / 2, size / 2, size / 2, 0, Math.PI * 2);
				context.clip();
				context.drawImage(image, (image.naturalWidth - side) / 2, (image.naturalHeight - side) / 2,
					side, side, 0, 0, size, size);
				try {
					// A redirected image must not prevent the chart from being saved as a PNG.
					context.getImageData(0, 0, 1, 1);
				} catch {
					return;
				}
				this.avatars.set(photo, cropped);
				this.scheduleLabels();
			};
			image.src = photo;
		}
		return this.avatars.get(photo);
	}

	fitLabel(value, width, size, weight = 400) {
		const label = this.labelText(value);
		const ctx = this.textContext;
		if (!ctx) return label;
		ctx.font = weight + " " + size + "px " + this.fontFamily;
		if (ctx.measureText(label).width <= width) return label;

		const characters = Array.from(label);
		let low = 0, high = characters.length;
		while (high - low > 1) {
			const mid = (low + high) >> 1;
			if (ctx.measureText(characters.slice(0, mid).join("") + "…").width <= width) low = mid;
			else high = mid;
		}
		return characters.slice(0, low).join("") + "…";
	}

	labelText(value) {
		return String(value || "").replace(/[{}|\r\n]/g, " ");
	}

	wrapEmployeeName(value, width) {
		const words = this.labelText(value).trim().split(/\s+/);
		let count = 1;
		while (count < words.length) {
			const line = words.slice(0, count + 1).join(" ");
			if (this.fitLabel(line, width, 13, 600) !== line) break;
			count += 1;
		}
		return [words.slice(0, count).join(" "), words.slice(count).join(" ")].filter(Boolean);
	}

	cardLabel(node) {
		const { width, padding } = ORG_CARD;
		const employee = node.type === "employee";
		const visual = employee ? ORG_PORTRAIT_SIZE : ORG_ICON_SIZE;
		const textWidth = width - padding * 2 - visual - 10;
		const lines = employee ? this.wrapEmployeeName(node.name, textWidth) : [node.name];
		const labels = lines.map((line) => "{" + (employee ? "employeeName" : "groupName") + "|" +
			this.fitLabel(line, textWidth, 13, 600) + "}");
		if (employee && node.title) labels.push("{description|" + this.fitLabel(node.title, textWidth, 11) + "}");
		if (employee && node.level != null) {
			labels.push("{description|" + this.fitLabel(__("Level {0}", [node.level]), textWidth, 11) + "}");
		}
		return { formatter: labels.join("\n"), position: node.head ? "insideTopRight" : "insideRight", align: "right" };
	}

	addCard(entry, items, colors, icons, active) {
		const { node, person, x, y, height } = entry;
		const { width, employeeHeight, headingHeight } = ORG_CARD;
		items.push({
			id: node.id, key: person?.key, x, y, name: node.name, headName: node.head?.name,
			title: person?.title, level: person?.level, symbol: "roundRect", symbolSize: [width, height],
			label: this.cardLabel(node),
			itemStyle: { color: colors.card, borderColor: active ? colors.highlight : colors.border,
				borderWidth: active ? 2 : 1 },
		});
		const visual = this.makeVisual(node, x, node.head ? y - employeeHeight / 2 : y, entry.index, icons);
		if (visual) items.push(visual);
		if (node.head) {
			const bodyY = y + headingHeight / 2;
			items.push({
				id: "head:" + node.id, headFor: person.key, x, y: bodyY,
				symbol: "rect", symbolSize: [width, employeeHeight], itemStyle: { color: "transparent" },
				label: this.cardLabel(person),
			});
			items.push(this.makeVisual(person, x, bodyY, entry.index, icons));
		}
	}

	makeVisual(node, x, y, index, icons) {
		const employee = node.type === "employee";
		const size = employee ? ORG_PORTRAIT_SIZE : ORG_ICON_SIZE;
		const visual = { id: "visual:" + node.id, x: x - ORG_CARD.width / 2 + ORG_CARD.padding + size / 2, y };
		if (!employee) {
			if (!icons[node.type]) return null;
			const image = "icon" + node.type;
			return {
				...visual, icon: node.type, headFor: node.head?.key, image, symbol: "roundRect", symbolSize: size,
				itemStyle: { color: "transparent" }, label: { formatter: "{" + image + "| }", position: "inside" },
			};
		}

		const initials = this.labelText(node.name).trim().split(/\s+/).slice(0, 2).map((part) => part[0] || "").join("");
		const token = node.photo ? "portrait" + index : "initials";
		return {
			...visual, portraitFor: node.key, photo: node.photo, image: token, symbol: "circle", symbolSize: size,
			itemStyle: { color: "transparent" }, label: { formatter: "{" + token + "|" + initials + "}", position: "inside" },
		};
	}

	addCounters({ node, x, y, height }, items) {
		if (!node.counts) return;
		const row = ORG_COUNTER;
		this.textContext.font = row.font + "px " + this.fontFamily;
		const metrics = ORG_METRICS.filter(({ field }) => node.counts[field] != null);
		const widths = metrics.map(({ field }) =>
			row.icon + row.space + this.textContext.measureText(String(node.counts[field])).width
		);
		const total = widths.reduce((sum, width) => sum + width, 0) + (metrics.length - 1) * row.gap;
		let left = x - total / 2;
		metrics.forEach(({ field, label }, index) => {
			const count = node.counts[field];
			items.push({
				id: "count:" + field + ":" + node.id, countFor: node.id, metric: field, count,
				x: left + widths[index] / 2, y: y + height / 2 + row.top + row.height / 2,
				symbol: "rect", symbolSize: [widths[index], row.height], itemStyle: { color: "transparent" },
				label: { formatter: "{countIcon" + field + "| }{countValue|" + count + "}", position: "inside" },
				metricLabel: __(label, null, "Organization Chart"),
			});
			left += widths[index] + row.gap;
		});
	}

	makeModel(colors) {
		const vertical = this.orientation === "vertical";
		const { width, employeeHeight, groupHeight, headingHeight } = ORG_CARD;
		const gap = vertical ? 60 + ORG_FOOTER : 60;
		let maxHeight = employeeHeight;
		const point = (main, cross) => vertical ? [cross, main] : [main, cross];
		const positions = Object.create(null);
		const entries = [];
		const sizes = [];
		const items = [];
		const connections = new OrganizationChartConnections();
		const reporting = new Set(this.reporting || []);
		const icons = Object.fromEntries(Object.entries(ORG_NODE_ICONS).map(([type, name]) =>
			[type, org_icon_image(name, colors.icon)]
		));
		let slot = 0;
		const place = (node, depth) => {
			const children = this.expanded.has(node.id) ? node.children?.map((child) => place(child, depth + 1)) || [] : [];
			const cross = children.length ? (children[0].cross + children[children.length - 1].cross) / 2 : slot++;
			const person = node.type === "employee" ? node : node.head;
			const height = node.head ? employeeHeight + headingHeight : person ? employeeHeight : groupHeight;
			const footer = node.counts ? ORG_FOOTER : 0;
			maxHeight = Math.max(maxHeight, height + footer);
			const mainSize = vertical ? height : width;
			sizes[depth] = Math.max(sizes[depth] || 0, mainSize);
			const entry = { node, person, depth, cross, height, footer, mainSize, children, index: entries.length };
			entries.push(entry);
			positions[node.id] = entry;
			if (node.head) positions[node.head.id] = entry;
			return entry;
		};
		this.roots.forEach((root) => { place(root, 0); slot += 0.4; });

		const pitch = vertical ? width + 22 : maxHeight + 20;
		const ranks = [];
		sizes.forEach((size, depth) => {
			ranks[depth] = depth ? ranks[depth - 1] + sizes[depth - 1] / 2 + gap + size / 2 : 0;
		});
		for (const entry of entries) {
			entry.cross *= pitch;
			entry.main = ranks[entry.depth];
			[entry.x, entry.y] = point(entry.main, entry.cross);
			entry.before = entry.main - entry.mainSize / 2;
			entry.after = entry.main + entry.mainSize / 2;
			this.addCard(entry, items, colors, icons, reporting.has(entry.person?.id));
			this.addCounters(entry, items);
			this.addBranch(entry, point, ranks, sizes, items, connections, colors);
		}
		this.addReportingLinks(positions, ranks, sizes, point, connections, colors.highlight, slot * pitch);
		const metricIcons = Object.fromEntries(ORG_METRICS.map(({ field, icon }) =>
			[field, org_icon_image(icon, colors.muted)]
		));
		return { ...this.modelBounds(entries, items, connections), positions, entries, icons, metricIcons };
	}

	addBranch(entry, point, ranks, sizes, items, connections, colors) {
		const { node, depth, cross, after, children } = entry;
		if (!node.children?.length) return;
		const bottom = after + (this.orientation === "vertical" ? entry.footer : 0);
		const toggleCenter = bottom + ORG_TOGGLE_OFFSET;
		const [x, y] = point(toggleCenter, cross);
		const halfToggle = ORG_TOGGLE_SIZE / 2;
		items.push({
			id: "toggle:" + node.id, toggle: node.id, x, y, symbol: "circle", symbolSize: ORG_TOGGLE_SIZE,
			label: { formatter: this.expanded.has(node.id) ? "−" : "+" },
			itemStyle: { color: colors.subtle, borderColor: colors.border, borderWidth: 1 },
		});
		connections.path([point(bottom, cross), point(toggleCenter - halfToggle, cross)]);
		if (!children.length) return;

		const nextEdge = ranks[depth + 1] - sizes[depth + 1] / 2;
		const stem = toggleCenter + halfToggle;
		const lane = (stem + nextEdge) / 2;
		const junction = point(lane, cross);
		connections.path([point(stem, cross), junction]);
		// The outside branches draw the shared rail. Interior branches attach directly to it.
		children.forEach((child, index) => {
			const turn = point(lane, child.cross);
			const end = point(ranks[child.depth] - child.mainSize / 2, child.cross);
			const outside = index === 0 || index === children.length - 1;
			connections.path(outside ? [junction, turn, end] : [turn, end], { arrow: true });
		});
	}

	addReportingLinks(positions, ranks, sizes, point, connections, color, outsideCross) {
		const style = { type: "dashed", color, width: 2, opacity: 1 };
		const vertical = this.orientation === "vertical";
		const crossOffset = (entry) => vertical && entry.footer ? ORG_CARD.width / 2 - 12 : 22;
		const laneOffset = 34 + (vertical ? ORG_FOOTER : 0);
		for (let index = 1; index < (this.reporting || []).length; index += 1) {
			const manager = positions[this.reporting[index]];
			const employee = positions[this.reporting[index - 1]];
			if (!manager || !employee) continue;
			const startCross = manager.cross + crossOffset(manager);
			const endCross = employee.cross + crossOffset(employee);
			const startLane = ranks[manager.depth] + sizes[manager.depth] / 2 + laneOffset;
			const endLane = ranks[employee.depth] + sizes[employee.depth] / 2 + laneOffset;
			const vertices = [point(manager.after, startCross), point(startLane, startCross)];
			if (startLane !== endLane) {
				const outside = outsideCross + 12 * index;
				vertices.push(point(startLane, outside), point(endLane, outside));
			}
			vertices.push(point(endLane, endCross), point(employee.after, endCross));
			connections.path(vertices, { style, arrow: true });
		}
	}

	modelBounds(entries, items, connections) {
		let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
		const include = (left, top, right, bottom) => {
			x0 = Math.min(x0, left);
			y0 = Math.min(y0, top);
			x1 = Math.max(x1, right);
			y1 = Math.max(y1, bottom);
		};
		for (const entry of entries) {
			const halfWidth = ORG_CARD.width / 2;
			const halfHeight = entry.height / 2;
			const toggle = entry.node.children?.length ? ORG_TOGGLE_OFFSET + ORG_TOGGLE_SIZE / 2 : 0;
			include(entry.x - halfWidth, entry.y - halfHeight, entry.x + halfWidth +
				(this.orientation === "horizontal" ? toggle : 0), entry.y + halfHeight + entry.footer +
				(this.orientation === "vertical" ? toggle : 0));
		}
		for (const point of connections.points.values()) include(point.x, point.y, point.x, point.y);
		x0 -= 16;
		y0 -= 16;
		x1 += 16;
		y1 += 16;
		for (const [id, x, y] of [["bounds:0", x0, y0], ["bounds:1", x1, y1]]) {
			items.push({ id, x, y, symbol: "none", symbolSize: 0, label: { show: false } });
		}
		return { items: items.concat(Array.from(connections.points.values())), links: connections.links, x0, y0, x1, y1 };
	}

	labelOption(zoom, colors) {
		const type = (fontSize, opts) => ({
			fontSize: fontSize * zoom, lineHeight: 16 * zoom, color: colors.text, ...opts,
		});
		const text = (size, width, opts) => type(size, {
			width: width * zoom, align: "left", ...opts,
		});
		const photo = (backgroundColor) => ({
			width: ORG_PORTRAIT_SIZE * zoom, height: ORG_PORTRAIT_SIZE * zoom,
			lineHeight: ORG_PORTRAIT_SIZE * zoom, borderRadius: ORG_PORTRAIT_SIZE * zoom / 2,
			align: "center", color: colors.text, fontSize: 20 * zoom, fontWeight: 600, backgroundColor,
		});
		const contentWidth = ORG_CARD.width - ORG_CARD.padding * 2 - 10;
		const employeeWidth = contentWidth - ORG_PORTRAIT_SIZE;
		const rich = {
			countValue: type(ORG_COUNTER.font, { color: colors.muted, padding: [0, 0, 0, ORG_COUNTER.space * zoom] }),
			groupName: text(13, contentWidth - ORG_ICON_SIZE, { fontWeight: 600 }),
			employeeName: text(13, employeeWidth, { fontWeight: 600 }),
			description: text(11, employeeWidth, { color: colors.muted }),
			initials: photo(colors.subtle),
		};
		// Keep the symbol a path for ECharts thumbnail. The icon is painted with its rich label.
		for (const [field, icon] of Object.entries(this.layout.metricIcons)) {
			const size = ORG_COUNTER.icon * zoom;
			rich["countIcon" + field] = {
				width: size, height: size, lineHeight: ORG_COUNTER.height * zoom,
				color: "transparent", backgroundColor: { image: icon },
			};
		}
		for (const [type, icon] of Object.entries(this.layout.icons)) {
			if (!icon) continue;
			const size = ORG_ICON_SIZE * zoom;
			rich["icon" + type] = {
				width: size, height: size, lineHeight: size, align: "center",
				color: "transparent", backgroundColor: { image: icon },
			};
		}
		for (const { image, photo: url } of this.layout.items) {
			if (!url) continue;
			const loaded = this.avatar(url);
			rich[image] = photo(loaded ? { image: loaded } : colors.subtle);
			if (loaded) rich[image].color = "transparent";
		}
		return {
			show: zoom > 0.14, color: colors.text, fontSize: 15 * zoom, fontFamily: this.fontFamily,
			distance: ORG_CARD.padding * zoom, rich,
		};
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
			tooltip: { show: true, formatter: (param) => frappe.utils.escape_html(param.title || "") },
			feature: {
				myZoomIn: action(__("Zoom In", null, "Organization Chart"), "in", () => this.stepZoom(1.25)),
				myZoomOut: action(__("Zoom Out", null, "Organization Chart"), "out", () => this.stepZoom(0.8)),
				myFit: action(__("Fit to Screen", null, "Organization Chart"), "fit", () => this.render("both")),
				myFitWidth: action(__("Fit to Width"), "width", () => this.render("width")),
				myFitHeight: action(__("Fit to Height"), "height", () => this.render("height")),
				myExpandAll: action(__("Expand All", null, "Organization Chart"), "expand", () => this.toggleAll(true)),
				myCollapseAll: action(__("Collapse All", null, "Organization Chart"), "collapse", () => this.toggleAll(false)),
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
		this.fontFamily = getComputedStyle(this.root).fontFamily;
		this.layout = this.makeModel(colors);
		const { x0, y0, x1, y1 } = this.layout;
		const graphWidth = x1 - x0, graphHeight = y1 - y0;
		const width = this.chart.getWidth(), height = this.chart.getHeight();
		const compact = width < 500;
		const thumbnail = compact ? { width: 66, height: 44, bottom: 6 } : { width: 148, height: 102, bottom: 12 };
		// On narrow screens the navigator needs its own space below the last row of cards.
		const top = 44, bottom = compact ? thumbnail.height + thumbnail.bottom : 14;
		const freeWidth = Math.max(64, width - 24);
		const freeHeight = Math.max(64, height - top - bottom);
		let zoom = camera?.zoom || 1;
		let center = camera?.center || [(x0 + x1) / 2, (y0 + y1) / 2];
		if (fit || !camera) {
			const zx = freeWidth / graphWidth, zy = freeHeight / graphHeight;
			zoom = Math.max(ORG_MIN_ZOOM, Math.min(ORG_MAX_ZOOM, fit === "width" ? zx :
				fit === "height" ? zy : Math.min(zx, zy, 1)));
			center = [
				x0 + Math.min(graphWidth, freeWidth / zoom) / 2,
				y0 + Math.min(graphHeight, freeHeight / zoom) / 2 + (bottom - top) / (2 * zoom),
			];
			if (fit === "readable" && zoom < ORG_READABLE_ZOOM) {
				const people = this.layout.entries.filter((entry) => entry.person);
				const selected = this.filters.employee.get_value();
				const focus = people.find((entry) => entry.person.key === this.selected)
					|| people.find((entry) => selected.includes(entry.person.key)) || people[0];
				if (focus) {
					zoom = ORG_READABLE_ZOOM;
					center = [focus.x, focus.y];
				}
			}
		} else if (anchor && this.layout.positions[anchor.id]) {
			const { x, y } = this.layout.positions[anchor.id];
			center = [x + (width / 2 - anchor.pixel[0]) / zoom, y + (height / 2 - anchor.pixel[1]) / zoom];
		}
		this.chart.setOption({
			animation: false,
			aria: { enabled: true, label: { description: __("Organization Chart") } },
			backgroundColor: colors.background,
			tooltip: {
				trigger: "item", renderMode: "html", confine: true,
				backgroundColor: colors.card, borderColor: colors.border, textStyle: { color: colors.text },
				formatter: ({ data }) => {
					if (data?.metric) return frappe.utils.escape_html(data.metricLabel + " · " + data.count);
					const person = this.layout.positions["employee:" + (data?.headFor || data?.portraitFor)]?.person;
					const card = person || data;
					return [card?.name, card?.headName, card?.title, card?.level == null ? "" : __("Reporting Level: {0}", [card.level])]
						.filter(Boolean).map((part) => frappe.utils.escape_html(part)).join("<br>");
				},
			},
			toolbox: this.toolbox(colors),
			thumbnail: {
				show: true, seriesId: ORG_SERIES, right: 12, ...thumbnail,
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
