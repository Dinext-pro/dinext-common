import { action, node } from "./portal/publication_widget_elements";

const layouts = new Set(["list", "cards", "masonry", "bento", "editorial"]);
const assets = new Map();

function loadAsset(name) {
	if (!assets.has(name)) {
		assets.set(name, new Promise((resolve, reject) => {
			const url = frappe.assets.bundled_asset(name);
			const stylesheet = name.endsWith(".css");
			const asset = document.createElement(stylesheet ? "link" : "script");
			if (stylesheet) {
				asset.rel = "stylesheet";
				asset.href = url;
			} else {
				asset.src = url;
			}
			asset.onload = resolve;
			asset.onerror = () => {
				asset.remove();
				assets.delete(name);
				reject(new Error(`Could not load ${name}`));
			};
			document.head.append(asset);
		}));
	}
	return assets.get(name);
}

function geometry(list) {
	const style = getComputedStyle(list);
	const width = list.clientWidth;
	const gap = parseFloat(style.columnGap);
	const minimum = parseFloat(style.getPropertyValue("--news-card-width"));
	const columns = width < 400 ? 1 : Math.max(1, Math.floor((width + gap) / (minimum + gap)));
	return { width, gap, columns };
}

function entry(list, item) {
	const cell = node(list, "li");
	const card = node(cell, "div", "", "dx-news-entry");
	if (item.cover_url) {
		const image = node(card, "img", "", "dx-news-image");
		image.alt = "";
		image.loading = "lazy";
		image.decoding = "async";
		image.addEventListener("error", () => image.remove(), { once: true });
		image.src = item.cover_url;
	}
	const text = node(card, "div", "", "dx-news-text");
	action(
		text, item.headline, ["Form", "Corporate News", item.name], {},
		"btn btn-link p-0 text-left text-wrap font-weight-bold dx-news-title"
	);
	if (item.subtitle) node(text, "p", item.subtitle, "dx-news-subtitle");
	const labels = [
		item.pinned && __("Pinned"),
		item.priority === "Urgent" && __("Urgent"),
		item.topic_label || item.topic,
		frappe.datetime.str_to_user(item.published_on),
	];
	node(text, "div", labels.filter(Boolean).join(" · "), "dx-news-meta text-muted small");
}

function renderItems(content, data, mode) {
	if (!data.items.length) node(content, "p", __("No matching publications"), "text-muted small");
	const list = node(content, "ul", "", "dx-news-list");
	list.dataset.layout = mode;
	list.dataset.size = data.card_size;
	for (const item of data.items) entry(list, item);
	if (data.show_all) action(content, __("All News"), ["List", "Corporate News", "List"]);
	if (data.can_create) {
		const button = node(content, "button", __("Create Publication"), "btn btn-default btn-xs mt-2");
		button.type = "button";
		button.onclick = () => frappe.new_doc("Corporate News");
	}
	return list;
}

dinext_common.dashboard.register("news_published", {
	mount(body, row) {
		const widget = node(body, "div", "", "widget h-100 mb-0 dx-published-articles");
		widget.dataset.newsWidget = row.id;
		const head = node(widget, "div", "", "widget-head mb-1");
		const label = node(head, "div", "", "widget-label");
		node(label, "h3", row.title, "widget-title");
		const content = node(widget, "div", "", "widget-body");
		let layout;
		let revision = 0;
		return {
			async refresh(data) {
				const generation = ++revision;
				const mode = layouts.has(data.display_mode) ? data.display_mode : "list";
				layout?.destroy?.();
				layout = null;
				const files = ["dinext-published-articles.bundle.css", `dinext-news-layout-${mode}.bundle.css`];
				if (mode === "masonry") files.push("dinext-news-layout-masonry.bundle.js");
				await Promise.all(files.map(loadAsset));
				if (generation !== revision || !body.isConnected) return;
				content.replaceChildren();
				const list = renderItems(content, data, mode);
				if (mode === "masonry") {
					layout = dinext_common.mountNewsMasonry(list, () => geometry(list));
				} else if (mode === "bento" || mode === "editorial") {
					layout = { resize() {
						list.dataset.columns = String(Math.min(3, geometry(list).columns));
					} };
				}
				layout?.resize();
			},
			resize() {
				layout?.resize();
			},
			destroy() {
				revision++;
				layout?.destroy?.();
			},
		};
	},
});
