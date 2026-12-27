// Desk v15's Global Search formatter assumes every hit is a Form and only
// shows snippets containing the literal query. Keep SearchDialog itself,
// including its navigation, categories, More buttons and keyboard behavior.
(() => {
	const escape = value => frappe.utils.escape_html(String(value ?? ""));

	function description(row, query) {
		if (row.dinext_path) {
			const identifier = row.name === row.dinext_title ? "" : row.name;
			return escape(row.dinext_excerpt || identifier);
		}
		const needle = query.toLowerCase();
		return (row.content || "").split(" ||| ")
			.filter(part => part.toLowerCase().includes(needle))
			.map(part => escape(part.replace(" &&& ", ": ").slice(0, 140)))
			.slice(0, 3).join(", ");
	}

	function groups(response, query, semantic = false) {
		const rows = response.message || [];
		const links = response.dinext_search_links || [];
		const matches = rows.filter(row => row.dinext_path).concat(links);
		matches.sort((a, b) => b.rank - a.rank);
		const sets = new Map();
		for (const row of matches.concat(rows.filter(item => !item.dinext_path))) {
			const title = row.doctype;
			if (!sets.has(title)) sets.set(title, { title, results: [], fetch_type: "Global" });
			sets.get(title).results.push({
				label: escape(row.dinext_title || row.name),
				value: row.name,
				description: (semantic ? __("By meaning") + " · " : "") + description(row, query),
				route: ["Form", title, row.name],
				image: row.image,
				dinext_path: row.dinext_path,
				dinext_semantic: semantic,
			});
		}
		return [...sets.values()];
	}

	function deskPath(value) {
		if (typeof value !== "string" || !value.startsWith("/app/")) return;
		const url = new URL(value, location.origin);
		if (url.origin === location.origin && url.pathname.startsWith("/app/")) {
			return url.pathname + url.search;
		}
	}

	function prepareSuggestion(event) {
		// Desk v15's set_route treats a query string as part of the last
		// path component. Supply the native item's click action only for
		// in-app results with parameters, leaving the default Enter action alone.
		const value = event.text?.value;
		const path = deskPath(value);
		if (!path?.includes("?")) return;
		const item = event.currentTarget.awesomplete?.get_item(value);
		if (item?.route?.[0] !== value || item.onclick || item.route_options) return;
		const original = event.originalEvent;
		item.onclick = () => {
			if (original?.ctrlKey || original?.metaKey || original?.shiftKey) {
				window.open(path, "_blank", "noopener");
			} else {
				frappe.router.push_state(path);
			}
		};
	}

	function install() {
		const dialog = frappe.searchdialog?.search;
		if (!frappe.boot?.dinext_global_search || !dialog || dialog.dinext_search_enabled) return;
		dialog.dinext_search_enabled = true;
		document.getElementById("navbar-search")?.addEventListener(
			"awesomplete-select", prepareSuggestion, true
		);
		frappe.search.utils.get_global_results = async (text, start, limit, doctype = "") => {
			// Frappe counts every rendered item for More. Only text hits advance its offset.
			const visible = dialog.$body.find(".result[data-dinext-semantic]");
			const semanticNames = new Set(visible.map((_, el) => el.dataset.dinextSemantic).get());
			if (start && doctype) start = Math.max(0, start - visible.length);
			const response = await frappe.call({
				method: "frappe.utils.global_search.search",
				args: { text, start, limit, doctype },
			});
			const result = groups(response, text);
			if (doctype && semanticNames.size) {
				for (const set of result) {
					set.results = set.results.filter(row => !semanticNames.has(row.value));
				}
			}
			return result;
		};

		// Frappe also refreshes after a typing pause and when paging. Only a
		// submission may leave the site. Sequence numbers discard stale model replies.
		let serial = 0;
		let pending;
		const init = dialog.init_search;
		dialog.init_search = function (keyword, type) {
			serial++;
			pending = type === "global_search" ? keyword : null;
			return init.call(this, keyword, type);
		};
		dialog.$input.on("input.dinext", () => { serial++; pending = null; });
		dialog.$wrapper.on("hide.bs.modal", () => { serial++; pending = null; });
		dialog.$input.on("keydown.dinext", event => {
			if (event.key !== "Enter" || event.isComposing || dialog.search !== dialog.searches.global_search) return;
			const text = dialog.$input.val().trim();
			if (!text || text.startsWith("#")) return;
			event.preventDefault();
			serial++;
			pending = text;
			dialog.$input.val(text);
			dialog.get_results(text);
		});

		async function supplement(sets, keyword, sequence) {
			const response = await frappe.call({
				method: "dinext_common.desk_search.desk_search.confirmed_results",
				args: { text: keyword }, type: "POST", quiet: true,
			});
			if (sequence !== serial || keyword !== dialog.current_keyword ||
				keyword !== dialog.$input.val() || !response.message?.length) return;
			const merged = sets.map(group => ({ ...group, results: [...group.results] }));
			let added = false;
			for (const group of groups(response, keyword, true)) {
				const previous = merged.find(item => item.title === group.title);
				if (!previous) {
					merged.push(group);
					added = true;
					continue;
				}
				const names = new Set(previous.results.map(item => item.value));
				for (const item of group.results) {
					if (!names.has(item.value)) {
						previous.results.push(item);
						added = true;
					}
				}
			}
			if (!added) return;
			const category = dialog.$body.find(".list-link.active").attr("data-category");
			const area = dialog.$body.find(".results-area");
			const offset = area.scrollTop();
			const pages = area.find(".more-results").detach();
			parse.call(dialog, merged, keyword);
			if (category) {
				dialog.$body.find(".list-link").filter((_, el) =>
					el.dataset.category === category).first().trigger("click");
			}
			const updated = dialog.$body.find(".results-area");
			if (pages.length) updated.find(".list-more").before(pages);
			updated.scrollTop(offset);
		}

		const parse = dialog.parse_results;
		dialog.parse_results = function (sets, keyword) {
			if (keyword !== this.current_keyword) return;
			parse.call(this, sets, keyword);
			if (pending === keyword && this.search === this.searches.global_search) {
				pending = null;
				supplement(sets, keyword, serial).catch(() => { /* Keep the standard results. */ });
			}
		};

		// The stock list renders the first 20 records, then fetches text pages.
		// Keep confirmed matches on the page even if the first 20 are all text.
		const fullList = dialog.render_full_list;
		dialog.render_full_list = function (type, results, fetchType) {
			if (!results.some(item => item.dinext_semantic)) {
				return fullList.call(this, type, results, fetchType);
			}
			const regular = results.filter(item => !item.dinext_semantic);
			const section = fullList.call(this, type, regular, fetchType);
			const body = section.find(".result-body");
			const more = body.find(".list-more").detach();
			for (const item of results) {
				if (item.dinext_semantic) body.append(this.render_result(type, item));
			}
			body.append(more);
			return section;
		};

		const render = dialog.render_result;
		dialog.render_result = function (type, result) {
			const element = render.call(this, type, result);
			if (result.dinext_semantic) element.attr("data-dinext-semantic", result.value);
			const path = deskPath(result.dinext_path);
			if (!path) return element;
			element.find("a").attr("href", path).on("click", event => {
				if (event.ctrlKey || event.metaKey || event.shiftKey) return;
				// Preserve the document and exact revision in the URL, even
				// when another revision is open in the same Desk page.
				event.preventDefault();
				event.stopPropagation();
				this.search_dialog.hide();
				frappe.router.push_state(path);
			});
			return element;
		};
	}

	$(document).on("toolbar_setup.dinext_global_search app_ready.dinext_global_search", install);
	$(install);
})();
