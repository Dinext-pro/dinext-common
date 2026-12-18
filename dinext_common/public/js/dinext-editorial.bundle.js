// Loaded on demand by Dinext Dashboard. All routes and values are scoped to the active viewer.
const PLAN = "Editorial Plan";
const ANALYTICS = "Publication Analytics";

function node(parent, tag, text, classes = "") {
	const child = document.createElement(tag);
	child.className = classes;
	child.textContent = text ?? "";
	parent.append(child);
	return child;
}

function action(parent, title, route, filters = {}, classes = "btn btn-link btn-xs text-left text-wrap") {
	const button = node(parent, "button", title, classes);
	button.type = "button";
	button.addEventListener("click", () => {
		frappe.route_options = { ...filters };
		frappe.set_route(route);
	});
	return button;
}

function report(parent, title, name, filters) {
	return action(parent, title, ["query-report", name], filters);
}

function publicationList(parent, items, editorial) {
	if (!items.length) node(parent, "p", __("No matching publications"), "text-muted small");
	const list = node(parent, "ul", "", "list-group list-group-flush");
	for (const item of items) {
		const entry = node(list, "li", "", "list-group-item bg-transparent px-0 py-2 text-break");
		const when = frappe.datetime.str_to_user(item.date || item.published_on);
		const topic = item.topic_label || item.topic;
		const labels = editorial
			? [item.status, topic, item.owner, item.ending ? __("Ends {0}", [when]) : when]
			: [item.pinned && __("Pinned"), item.priority === "Urgent" && __("Urgent"), topic, when];
		action(
			entry,
			item.headline,
			["Form", "Corporate News", item.name],
			{},
			"btn btn-link p-0 text-left text-wrap text-break font-weight-bold"
		);
		node(entry, "div", labels.filter(Boolean).join(" · "), "text-muted small mt-1");
	}
}

const handlers = {
	news_published(parent, data) {
		publicationList(parent, data.items, false);
		if (data.show_all) action(parent, __("All News"), ["List", "Corporate News", "List"]);
		if (data.can_create) {
			const button = node(parent, "button", __("Create Publication"), "btn btn-default btn-xs mt-2");
			button.type = "button";
			button.onclick = () => frappe.new_doc("Corporate News");
		}
	},
	news_links(parent, data) {
		for (const item of data.items) {
			action(
				parent,
				item.label,
				item.route,
				item.filters,
				"btn btn-link btn-sm d-block text-left text-wrap w-100"
			);
		}
	},
	news_counter(parent, data, row) {
		const button = report(parent, data.count, PLAN, { queue: data.queue });
		button.className = "btn btn-link p-0 text-left w-100";
		button.setAttribute("aria-label", row.title + " " + data.count);
		button.replaceChildren();
		node(button, "span", data.count, "h3 mb-0");
	},
	news_queue(parent, data) {
		publicationList(parent, data.items, true);
		report(parent, __("Show All"), PLAN, { queue: data.queue });
	},
	news_trend(parent, data) {
		report(parent, __("Editorial Plan"), PLAN, data.filters);
		if (!data.values.length) {
			node(parent, "p", __("No confirmed releases in this period"), "text-muted small");
			return;
		}
		const holder = node(parent, "div");
		const chart = new frappe.Chart(holder, {
			type: "bar",
			height: 156,
			data: {
				labels: data.labels.map((value) => frappe.utils.escape_html(value)),
				datasets: [{ name: __("Publications"), values: data.values }],
			},
		});
		return chart;
	},
	news_activity(parent, data) {
		report(parent, __("Publication Analytics"), ANALYTICS, data.filters);
		for (const metric of data.summary) {
			const row = node(parent, "div", "", "d-flex justify-content-between py-2 border-bottom");
			node(row, "span", metric.label);
			node(row, "strong", metric.count);
		}
		if (data.message) node(parent, "p", data.message, "text-muted small mt-2");
	},
};

for (const [kind, render] of Object.entries(handlers)) {
	dinext_common.dashboard.register(kind, {
		mount(body, row) {
			const card = node(body, "div", "", "widget h-100 mb-0");
			card.dataset.newsWidget = row.id;
			const title = node(card, "div", "", "widget-head mb-1");
			const label = node(title, "div", "", "widget-label");
			node(label, "h3", row.title, "widget-title");
			const content = node(card, "div", "", "widget-body");
			let chart;
			return {
				refresh(data) {
					chart?.destroy?.();
					title.hidden = Boolean(data.single);
					content.replaceChildren();
					chart = render(content, data, row);
				},
				resize() {
					chart?.resize?.();
				},
				destroy() {
					chart?.destroy?.();
				},
			};
		},
	});
}
