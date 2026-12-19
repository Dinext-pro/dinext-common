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

function icon(parent, glyph, label) {
	const mark = node(parent, "span", "", "dx-news-icon");
	mark.title = label;
	mark.setAttribute("role", "img");
	mark.setAttribute("aria-label", label);
	mark.innerHTML = frappe.utils.icon(`es-line-${glyph}`, "sm");
}

function setColor(card, color) {
	if (!/^#[0-9a-f]{6}$/i.test(color ?? "")) return;
	const [red, green, blue] = [1, 3, 5].map((index) => {
		const channel = parseInt(color.slice(index, index + 2), 16) / 255;
		return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
	});
	const luminance = red * 0.2126 + green * 0.7152 + blue * 0.0722;
	card.style.setProperty("--dx-news-bg", color);
	card.style.setProperty("--dx-news-fg", luminance > Math.sqrt(0.0525) - 0.05 ? "#000" : "#fff");
}

function rating(text, ratings) {
	const line = node(text, "div", "", "dx-news-ratings small");
	icon(line, "star", __("Ratings"));
	if (ratings.count) {
		node(line, "span", format_number(ratings.average, null, 2), "dx-news-score")
			.title = __("Average Rating (1-5)");
	}
	node(line, "span", ratings.count ? `(${ratings.count})` : "0", "dx-news-rating-count");
}

function entry(list, item) {
	const cell = node(list, "li");
	const card = node(cell, "a", "", "dx-news-entry");
	card.href = frappe.utils.get_form_link("Corporate News", item.name);
	setColor(card, item.background_color);
	if (item.cover_url) {
		const image = node(card, "img", "", "dx-news-image");
		image.alt = "";
		image.loading = "lazy";
		image.decoding = "async";
		image.addEventListener("error", () => image.remove(), { once: true });
		image.src = item.cover_url;
	}
	const text = node(card, "div", "", "dx-news-text");
	node(text, "span", item.headline, "font-weight-bold dx-news-title");
	if (item.subtitle) node(text, "p", item.subtitle, "dx-news-subtitle");
	const meta = node(text, "div", "", "dx-news-meta small");
	if (item.pinned) icon(meta, "pin", __("Pinned"));
	if (item.priority === "Urgent") icon(meta, "alert-triangle", __("Urgent"));
	const labels = [item.topic_label || item.topic, frappe.datetime.str_to_user(item.published_on)];
	node(meta, "span", labels.filter(Boolean).join(" · "), "dx-news-caption");
	if (item.ratings) rating(text, item.ratings);
	return cell;
}

function renderActions(content, data) {
	if (data.show_all) action(content, __("All News"), ["List", "Corporate News", "List"]);
	if (data.can_create) {
		const button = node(content, "button", __("Create Publication"), "btn btn-default btn-xs mt-2");
		button.type = "button";
		button.onclick = () => frappe.new_doc("Corporate News");
	}
}

function renderItems(content, data, mode) {
	if (data.pagination) renderActions(content, data);
	if (!data.items.length) node(content, "p", __("No matching publications"), "text-muted small");
	const list = node(content, "ul", "", "dx-news-list");
	list.dataset.layout = mode;
	list.dataset.size = data.card_size;
	for (const item of data.items) entry(list, item);
	if (!data.pagination) renderActions(content, data);
	return list;
}

function mountPagination(list, data, onAppend) {
	const { cursor: initialCursor, ...scope } = data.pagination;
	let cursor = initialCursor;
	let active = true;
	let loading = false;
	const seen = new Set(data.items.map((item) => item.name));
	const button = node(list.parentElement, "button", __("Load more"), "btn btn-default btn-xs dx-news-more");
	button.type = "button";
	const observer = window.IntersectionObserver
		? new IntersectionObserver((entries) => {
			if (entries.some((entry) => entry.isIntersecting)) load();
		})
		: null;

	async function load() {
		if (!active || loading || !cursor) return;
		loading = true;
		observer?.unobserve(button);
		button.disabled = true;
		button.textContent = __("Loading...");
		try {
			const { message: page } = await frappe.call({
				method: "dinext_common.portal.editorial.get_published_articles_page",
				type: "GET",
				args: { ...scope, cursor: JSON.stringify(cursor) },
				silent: true,
			});
			if (!active) return;
			const cells = [];
			for (const item of page.items) {
				if (seen.has(item.name)) continue;
				seen.add(item.name);
				cells.push(entry(list, item));
			}
			onAppend(cells);
			cursor = page.next_cursor;
			if (cursor) {
				button.textContent = __("Load more");
				observer?.observe(button);
			} else {
				button.remove();
			}
		} catch {
			if (active) button.textContent = __("Retry");
		} finally {
			loading = false;
			button.disabled = false;
		}
	}

	button.onclick = load;
	observer?.observe(button);
	return () => {
		active = false;
		observer?.disconnect();
		button.remove();
	};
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
		let stopPaging;
		let revision = 0;
		return {
			async refresh(data) {
				const generation = ++revision;
				const mode = layouts.has(data.display_mode) ? data.display_mode : "list";
				stopPaging?.();
				stopPaging = null;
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
				if (data.pagination) stopPaging = mountPagination(list, data, (cells) => layout?.append?.(cells));
			},
			resize() {
				layout?.resize();
			},
			destroy() {
				revision++;
				stopPaging?.();
				layout?.destroy?.();
			},
		};
	},
});
