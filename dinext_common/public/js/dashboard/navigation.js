const MAX_RECENT_ROUTES = 50;
const PAGE_SKIP = new Set(["setup-wizard", "social", "recorder"]);
const resolve_sprite = (icon_name) => {
	if (icon_name.startsWith("es-")) {
		return "/assets/frappe/icons/espresso/icons.svg";
	}
	return "/assets/frappe/icons/timeless/icons.svg";
};

const is_font_icon = (icon_name) => {
	const name = String(icon_name || "").trim();
	return /^(fa |fa-|octicon |octicon-|glyphicon |glyphicon-|icon-)/.test(name);
};

const make_icon = (icon_name, size = "sm") => {
	if (!icon_name) {
		return null;
	}

	const name = String(icon_name).trim();
	if (!name) {
		return null;
	}

	if (is_font_icon(name)) {
		const wrap = document.createElement("span");
		wrap.className = "dinext-workspace-hub__type-icon";
		const el = document.createElement("i");
		el.className = name;
		el.setAttribute("aria-hidden", "true");
		wrap.append(el);
		return wrap;
	}

	if (!frappe.utils || !frappe.utils.icon) {
		return null;
	}

	const wrap = document.createElement("span");
	wrap.className = "dinext-workspace-hub__type-icon";
	wrap.innerHTML = frappe.utils.icon(name, size);

	const use = wrap.querySelector("use");
	if (!use) {
		return wrap;
	}

	const ref = use.getAttribute("href") || use.getAttribute("xlink:href") || "";
	if (ref.startsWith("#")) {
		const href = `${resolve_sprite(name)}${ref}`;
		use.setAttribute("href", href);
		use.setAttribute("xlink:href", href);
	}

	return wrap;
};

// Keep the Desk title node and its controls intact when the widget refreshes.
export function mountWidgetHeading(title, icon, head) {
	let line = title;
	let label = title;
	if (head) {
		line = document.createElement("div");
		title.before(line);
		line.append(title);
	} else {
		label = document.createElement("span");
		label.append(...title.childNodes);
		line.append(label);
	}
	title.title ||= label.textContent.trim();
	label.classList.add("dx-widget-heading-title");
	line.classList.add("dx-widget-heading-line");
	(head || line).classList.add("dx-widget-heading");
	if (icon) {
		icon.classList.add("dx-widget-heading-icon");
		icon.setAttribute("aria-hidden", "true");
		line.prepend(icon);
	}
}

const navigate_route = (route, event) => {
	if (!route) {
		return;
	}
	if (event.ctrlKey || event.metaKey || event.shiftKey || event.button === 1) {
		return;
	}
	event.preventDefault();
	if (/^https?:\/\//i.test(route)) {
		window.open(route, "_blank", "noopener");
		return;
	}
	const path = route.replace(/^\/app\//, "").replace(/^\//, "");
	const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
	if (parts.length) {
		frappe.set_route(...parts);
	}
};

const make_card = (item) => {
	const link = document.createElement("a");
	link.className = "dinext-workspace-hub__card";
	link.href = item.route;
	// The editor action uses a query string. Passing it to set_route as part of the slug
	// would make Desk look for a different Workspace.
	if (!item.edit_layout) link.addEventListener("click", (event) => navigate_route(item.route, event));

	const icon = make_icon(item.icon, "md");
	if (icon) icon.className = "dinext-workspace-hub__card-icon";

	const body = document.createElement("div");
	body.className = "dinext-workspace-hub__card-body";
	const title = document.createElement("div");
	title.className = "dinext-workspace-hub__card-title";
	title.textContent = __(item.label);
	body.append(title);
	mountWidgetHeading(title, icon);
	if (item.description) {
		const description = document.createElement("div");
		description.className = "dinext-workspace-hub__card-description";
		description.textContent = __(item.description);
		body.append(description);
	}
	link.append(body);
	return link;
};

const make_type_badge = (item) => {
	const badge = document.createElement("span");
	badge.className = "dinext-workspace-hub__type-badge";
	const type_label = __(item.type_label || item.doctype || "");
	badge.title = type_label;
	badge.setAttribute("aria-label", type_label);
	const icon = make_icon(item.icon || "file", "xs");
	if (icon) {
		badge.append(icon);
	}
	return badge;
};

const desk_slug = (doctype) => {
	const scrubbed =
		frappe.scrub && typeof frappe.scrub === "function"
			? frappe.scrub(doctype)
			: String(doctype || "")
					.toLowerCase()
					.replace(/ /g, "_");
	return String(scrubbed).replace(/_/g, "-");
};

const as_route_parts = (route) => {
	if (Array.isArray(route)) {
		return route.filter((part) => part !== undefined && part !== null && String(part).length);
	}
	return String(route || "")
		.replace(/^\/app\//, "")
		.split("/")
		.filter(Boolean);
};

const route_key = (parts) => parts.join("/");

const is_useful_page = (parts) => {
	if (!parts.length || PAGE_SKIP.has(parts[0])) {
		return false;
	}
	if (parts[0] === "Form") {
		const name = parts.slice(2).join("/");
		return parts.length >= 3 && !String(name).toLowerCase().startsWith("new-");
	}
	if (["List", "Tree", "Workspaces", "query-report"].includes(parts[0])) {
		return parts.length >= 2;
	}
	return parts.length === 1;
};

const allowed_workspaces = () => (window.frappe && frappe.boot && frappe.boot.allowed_workspaces) || [];

const workspace_slug = (value) => {
	if (window.frappe && frappe.router && frappe.router.slug) {
		return frappe.router.slug(value);
	}
	return desk_slug(value);
};

const workspace_page = (parts) => {
	if (parts[0] !== "Workspaces") {
		return null;
	}
	const title = parts[parts.length - 1];
	const slug = workspace_slug(title);
	return (
		allowed_workspaces().find((page) => {
			const name = (page && page.name) || "";
			const page_title = (page && page.title) || "";
			return (
				name === title ||
				page_title === title ||
				workspace_slug(name) === slug ||
				workspace_slug(page_title) === slug
			);
		}) || null
	);
};

const doctype_icon = (doctype) => {
	const meta = window.frappe && frappe.get_meta && frappe.get_meta(doctype);
	return (meta && meta.icon) || "";
};

const form_title_field = (doctype) => {
	const meta = window.frappe && frappe.get_meta && frappe.get_meta(doctype);
	if (!meta) {
		return "";
	}
	const title_field =
		typeof meta.get_title_field === "function" ? meta.get_title_field() : meta.title_field;
	if (!title_field || title_field === "name") {
		return "";
	}
	if (typeof meta.has_field === "function" && !meta.has_field(title_field)) {
		return "";
	}
	return title_field;
};

const with_doctype = (doctype) =>
	new Promise((resolve) => {
		if (window.frappe && frappe.model && frappe.model.with_doctype) {
			frappe.model.with_doctype(doctype, () => resolve());
			return;
		}
		resolve();
	});

const page_label = (parts) => {
	if (parts[0] === "Form" && parts.length >= 3) {
		return parts.slice(2).join("/");
	}
	if (parts[0] === "List" && parts[2] === "Report" && parts[3]) {
		return __("{0} Report", [__(parts.slice(3).join("/"))]);
	}
	if (parts[0] === "List" && parts[1]) {
		return __("{0} List", [__(parts[1])]);
	}
	if (parts[0] === "Tree" && parts[1]) {
		return __("{0} Tree", [__(parts[1])]);
	}
	if (parts[0] === "Workspaces") {
		const page = workspace_page(parts);
		const title = (page && (page.title || page.name)) || parts[parts.length - 1];
		return __(title);
	}
	if (parts[0] === "query-report" && parts[1]) {
		return __("{0} Report", [__(parts.slice(1).join("/"))]);
	}
	if (window.frappe && frappe.utils && frappe.utils.get_route_label) {
		return frappe.utils.get_route_label(parts.join("/"));
	}
	return parts.join(" / ");
};

const page_icon = (parts) => {
	if (parts[0] === "List") {
		return doctype_icon(parts[1]) || "list";
	}
	if (parts[0] === "Form") {
		return doctype_icon(parts[1]) || "file";
	}
	if (parts[0] === "Tree") {
		return "folder-normal";
	}
	if (parts[0] === "Workspaces") {
		const page = workspace_page(parts);
		return (page && page.icon) || "layout";
	}
	if (parts[0] === "query-report") {
		return "table";
	}
	return "file";
};

const make_page_item = ({ parts, route }) => {
	const item = {
		title: page_label(parts),
		route,
		icon: page_icon(parts),
		type_label: __(parts[0] || ""),
	};
	if (parts[0] === "Form" && parts.length >= 3) {
		item.doctype = parts[1];
		item.name = parts.slice(2).join("/");
	}
	return item;
};

const unwrap_title_value = (result, field) => {
	if (result == null) {
		return "";
	}
	if (typeof result === "string" || typeof result === "number") {
		return String(result);
	}
	if (result[field]) {
		return String(result[field]);
	}
	const message = result.message;
	if (typeof message === "string" || typeof message === "number") {
		return String(message);
	}
	if (message && message[field]) {
		return String(message[field]);
	}
	return "";
};

const apply_form_titles = (items, doctype, title_field, rows) => {
	const titles = {};
	(rows || []).forEach((row) => {
		if (!row || !row.name) {
			return;
		}
		titles[row.name] = unwrap_title_value(row, title_field) || row.name;
	});
	items.forEach((item) => {
		if (item.doctype === doctype && titles[item.name]) {
			item.title = titles[item.name];
		}
	});
};

const fetch_form_titles = (doctype, names, title_field) => {
	if (window.frappe && frappe.db && frappe.db.get_list) {
		return frappe.db
			.get_list(doctype, {
				filters: { name: ["in", names] },
				fields: ["name", title_field],
				limit: names.length,
			})
			.then((rows) => rows || []);
	}
	if (!window.frappe || !frappe.db || !frappe.db.get_value) {
		return Promise.resolve([]);
	}
	return Promise.all(
		names.map((name) =>
			frappe.db
				.get_value(doctype, name, title_field)
				.then((result) => ({
					name,
					[title_field]: unwrap_title_value(result, title_field),
				}))
				.catch(() => null)
		)
	).then((rows) => rows.filter(Boolean));
};

const enrich_form_titles = (items) => {
	const forms = (items || []).filter((item) => item.doctype && item.name);
	if (!forms.length) {
		return Promise.resolve(items);
	}
	const by_doctype = new Map();
	forms.forEach((item) => {
		const names = by_doctype.get(item.doctype) || [];
		if (!names.includes(item.name)) {
			names.push(item.name);
		}
		by_doctype.set(item.doctype, names);
	});
	const jobs = [...by_doctype.entries()].map(([doctype, names]) =>
		with_doctype(doctype)
			.then(() => {
				const title_field = form_title_field(doctype);
				if (!title_field) {
					return;
				}
				return fetch_form_titles(doctype, names, title_field).then((rows) =>
					apply_form_titles(forms, doctype, title_field, rows)
				);
			})
			.catch(() => {})
	);
	return Promise.all(jobs).then(() => items);
};

const current_workspace_key = () => {
	const route =
		(window.frappe && frappe.get_route && frappe.get_route()) ||
		(window.frappe && frappe.router && frappe.router.current_route) ||
		[];
	if (Array.isArray(route) && route[0] === "Workspaces") {
		return route_key(as_route_parts(route));
	}
	return "";
};

const collect_recent_routes = () => {
	const history = (window.frappe && frappe.route_history) || [];
	const skip_current = current_workspace_key();
	const seen = new Set();
	const out = [];
	for (let i = history.length - 1; i >= 0; i -= 1) {
		const parts = as_route_parts(history[i]);
		if (!is_useful_page(parts)) {
			continue;
		}
		const key = route_key(parts);
		if ((skip_current && key === skip_current) || seen.has(key)) {
			continue;
		}
		seen.add(key);
		out.push(parts);
		if (out.length >= MAX_RECENT_ROUTES) {
			break;
		}
	}
	return out;
};

const make_page_chip = (item) => {
	const link = document.createElement("a");
	link.className = "dinext-workspace-hub__page-chip";
	link.href = item.route;
	const title_text = item.title || item.name || "";
	if (item.doctype) {
		const bits = [__(item.doctype), title_text];
		if (item.name && item.name !== title_text) {
			bits.push(item.name);
		}
		link.title = bits.join(" · ");
	} else {
		link.title = title_text;
	}
	const icon = make_icon(item.icon || "file", "xs");
	if (icon) {
		icon.classList.add("dinext-workspace-hub__page-chip-icon");
		link.append(icon);
	}
	const title = document.createElement("span");
	title.className = "dinext-workspace-hub__page-chip-title";
	title.textContent = title_text;
	link.append(title);
	link.addEventListener("click", (event) => navigate_route(item.route, event));
	return link;
};

const make_page_row = (row, items) => {
	if (!items || !items.length) {
		return null;
	}

	const wrap = document.createElement("div");
	wrap.className = "dinext-workspace-hub__page-row";
	make_column_heading(wrap, row);
	const chips = document.createElement("div");
	chips.className = "dinext-workspace-hub__page-chips";
	items.forEach((item) => chips.append(make_page_chip(item)));
	wrap.append(chips);
	return wrap;
};

const make_record_link = (item) => {
	const link = document.createElement("a");
	link.className = "dinext-workspace-hub__record";
	link.href = item.route;
	const title_text = item.title || item.name;
	link.title = title_text;
	link.append(make_type_badge(item));
	const title = document.createElement("span");
	title.className = "dinext-workspace-hub__record-title";
	title.textContent = title_text;
	link.append(title);
	link.addEventListener("click", (event) => navigate_route(item.route, event));
	return link;
};

const make_column_heading = (parent, row) => {
	const title = document.createElement("div");
	title.className = "dinext-workspace-hub__list-title";
	title.textContent = __(row.title);
	parent.append(title);
	mountWidgetHeading(title, make_icon(row.icon));
	if (row.description) {
		const description = document.createElement("small");
		description.className = "text-muted";
		description.textContent = row.description;
		parent.append(description);
	}
};

const make_list = (row, items) => {
	if (!items || !items.length) {
		return null;
	}

	const wrap = document.createElement("div");
	wrap.className = "dinext-workspace-hub__list";
	make_column_heading(wrap, row);
	const ul = document.createElement("ul");
	ul.className = "dinext-workspace-hub__list-items";
	items.forEach((item) => {
		const li = document.createElement("li");
		li.append(make_record_link(item));
		ul.append(li);
	});
	wrap.append(ul);
	return wrap;
};

const make_create_bar = (actions) => {
	if (!actions || !actions.length) {
		return null;
	}

	const buttons = document.createElement("div");
	buttons.className = "dinext-workspace-hub__create-buttons";
	actions.forEach((action) => {
		const button = document.createElement("button");
		button.type = "button";
		button.className = "dinext-workspace-hub__create-btn";
		const label_text = __(action.label || action.doctype);
		button.title = action.description || label_text;
		const icon = make_icon(action.icon || "add", "xs");
		if (icon) {
			icon.className = "dinext-workspace-hub__create-btn-icon dx-widget-heading-icon";
			icon.setAttribute("aria-hidden", "true");
			button.append(icon);
		}
		const label = document.createElement("span");
		label.className = "dinext-workspace-hub__create-btn-label";
		label.textContent = label_text;
		button.append(label);
		button.addEventListener("click", (event) => {
			event.preventDefault();
			if (frappe.new_doc) {
				frappe.new_doc(action.doctype);
			} else {
				frappe.set_route("Form", action.doctype, "new");
			}
		});
		buttons.append(button);
	});
	return buttons;
};

const tour_kit = () => window.dinext_common && dinext_common.ui_tour;

const clear_tour_anchors = (hub) => {
	const kit = tour_kit();
	if (kit && typeof kit.clear_anchors === "function") {
		kit.clear_anchors(hub);
	}
};

const tour_scrub = (value) => {
	const scrubbed =
		frappe.scrub && typeof frappe.scrub === "function"
			? frappe.scrub(value)
			: String(value || "")
					.toLowerCase()
					.replace(/ /g, "_");
	return String(scrubbed).replace(/_/g, "-");
};

const card_tour_id = (route) => {
	const raw = String(route || "").trim();
	if (!raw) {
		return "";
	}
	if (/^https?:\/\//i.test(raw)) {
		try {
			const url = new URL(raw);
			const parts = url.pathname.split("/").filter(Boolean);
			return parts.length ? parts[parts.length - 1] : url.host.replace(/[^\w.-]+/g, "-");
		} catch (error) {
			return "";
		}
	}
	const parts = raw
		.replace(/^\/app\//, "")
		.replace(/^\//, "")
		.split("/")
		.filter(Boolean);
	return parts.length ? parts[parts.length - 1] : "";
};

const add_tour_id = (node, id) => {
	if (!node || !id) {
		return;
	}
	const current = String(node.getAttribute("data-dinext-tour") || "")
		.split(/\s+/)
		.filter(Boolean);
	if (!current.includes(id)) {
		current.push(id);
		node.setAttribute("data-dinext-tour", current.join(" "));
	}
};

const sync_tour_anchors = (hub) => {
	const kit = tour_kit();
	if (!hub || !hub.isConnected) {
		if (hub) {
			clear_tour_anchors(hub);
		}
		return;
	}
	if (!kit || typeof kit.observe !== "function") {
		return;
	}
	kit.observe(hub);
};

export { collect_recent_routes, make_icon, clear_tour_anchors, sync_tour_anchors };

export function navigation(row, landmarks = {}) {
	const { kind, title, data, icon, description } = row;
	if (kind === "navigation") {
		const card = make_card({ label: title, description, icon, route: data.route, edit_layout: data.edit_layout });
		const id = card_tour_id(data.route);
		if (id) add_tour_id(card, `card:${id}`);
		add_tour_id(card, landmarks[data.route.replace(/\/$/, "")]);
		return card;
	}
	if (kind === "create") {
		return make_create_bar([{ ...data, label: title, icon, description }]).firstElementChild;
	}
	if (kind === "recent" || kind === "frequent") {
		const items = data.items.map(make_page_item);
		const node = make_page_row(row, items);
		if (node)
			enrich_form_titles(items).then(() => {
				if (node.isConnected)
					node.querySelector(".dinext-workspace-hub__page-chips").replaceChildren(...items.map(make_page_chip));
			});
		return node;
	}
	return make_list(row, data.items);
}

export function sectionAnchors(root) {
	for (const node of root.querySelectorAll("[data-widget-id]")) {
		add_tour_id(node, "widget:" + node.dataset.widgetId);
	}
	let directions = false;
	let personal = false;
	for (const group of root.querySelectorAll("[data-dinext-section]")) {
		const key = tour_scrub(group.dataset.dinextSection);
		add_tour_id(group, "section:" + key);
		if (!directions && group.querySelector(".dinext-workspace-hub__card")) {
			add_tour_id(group.querySelector("h3"), "directions");
			directions = true;
		}
		const titles = [...group.querySelectorAll("[data-list] .dinext-workspace-hub__list-title")];
		if (titles.length) {
			const lists = group.querySelector(".dinext-workspace-hub__lists") || titles[0];
			add_tour_id(lists, "lists:" + key);
			if (!personal) {
				add_tour_id(lists, "personal-lists");
				personal = true;
			}
		}
	}
	sync_tour_anchors(root);
	tour_kit()?.mark_ready(root);
}
