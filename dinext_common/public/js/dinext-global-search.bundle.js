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

	function groups(response, query) {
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
				description: description(row, query),
				route: ["Form", title, row.name],
				image: row.image,
				dinext_path: row.dinext_path,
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
			const response = await frappe.call({
				method: "frappe.utils.global_search.search",
				args: { text, start, limit, doctype },
			});
			return groups(response, text);
		};

		const parse = dialog.parse_results;
		dialog.parse_results = function (sets, keyword) {
			if (keyword === this.current_keyword) return parse.call(this, sets, keyword);
		};

		const render = dialog.render_result;
		dialog.render_result = function (type, result) {
			const element = render.call(this, type, result);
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
