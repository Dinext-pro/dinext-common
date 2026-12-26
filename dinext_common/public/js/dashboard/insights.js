import { employeeAvatar, employeeLabel } from "./employee-avatar";

function element(parent, tag, text = "", classes = "") {
	const node = document.createElement(tag);
	node.className = classes;
	node.textContent = text;
	parent.append(node);
	return node;
}

function button(parent, label, onClick, classes = "btn btn-default btn-xs") {
	const node = element(parent, "button", label, classes);
	node.type = "button";
	node.addEventListener("click", onClick);
	return node;
}

function link(parent, item, classes = "btn btn-link btn-xs") {
	if (item?.parts) {
		return button(parent, item.label, () => {
			if (Object.keys(item.filters || {}).length) frappe.route_options = { ...item.filters };
			return frappe.set_route(item.parts);
		}, classes);
	}
	if (/^\/(app|helpdesk)(\/|$)/.test(item?.url || "")) {
		const anchor = element(parent, "a", item.label, classes);
		anchor.href = item.url;
		return anchor;
	}
}

function empty(parent, message) {
	element(parent, "p", message, "text-muted small my-2");
}

const unavailable = {
	profile: "No active employee dossier is linked to this account",
	source: "This data source is unavailable",
	helpdesk: "Helpdesk is unavailable on this site",
};

function register(kind, handler, { card = true } = {}) {
	const dashboard = dinext_common.dashboard;
	dashboard.register(kind, {
		mount(body, row) {
			const classes = card ? "widget portal-cabinet-panel dx-insight"
				: kind === "portal_profile" ? "portal-cabinet-profile" : "portal-cabinet-action";
			const container = element(body, "div", "", classes);
			container.dataset.portalWidget = row.id;
			if (card) {
				const header = element(container, "div", "", "widget-head");
				const label = element(header, "div", "", "widget-label");
				element(label, "h3", row.title, "widget-title");
				if (row.description) element(label, "div", row.description, "dx-meta");
			}
			const parent = element(container, "div", "", card ? "widget-body" : "");
			let view, workspace, options, sequence = 0;
			options = JSON.parse(row.options || "{}");
			async function change(values) {
				const request = ++sequence;
				try {
					const nextOptions = { ...options, ...values };
					const next = await dashboard.call("preview_widget", {
						workspace, definition: { kind, options: JSON.stringify(nextOptions) },
					});
					if (request !== sequence || !parent.isConnected || !next) return;
					options = nextOptions;
					await refresh(next.data);
				} catch {
					if (request === sequence && parent.isConnected) {
						frappe.show_alert({ message: __("Unable to load widget."), indicator: "red" });
					}
				}
			}
			async function refresh(data) {
				const request = ++sequence;
				workspace = data.workspace;
				view?.destroy?.();
				parent.replaceChildren();
				if (data.unavailable) {
					empty(parent, __(unavailable[data.unavailable] || unavailable.source));
					return;
				}
				const next = await handler(parent, data, change);
				if (request === sequence && parent.isConnected) view = next;
				else next?.destroy?.();
			}
			return {
				refresh,
				resize: () => view?.resize?.(),
				destroy() {
					sequence++;
					view?.destroy?.();
				},
			};
		},
	});
}

// The adjacent localized text carries the values for assistive technologies.
function avatar(parent, name, photo) {
	const image = employeeAvatar(name, photo);
	parent.append(image);
	return image;
}

function bar(parent, percent, plan = null) {
	const track = element(parent, "div", "", "dx-track");
	track.setAttribute("aria-hidden", "true");
	const width = (amount) => Math.min(100, Math.max(0, Number(amount) || 0)) + "%";
	element(track, "span").style.width = width(percent);
	if (plan != null) element(track, "i").style.insetInlineStart = width(plan);
	return track;
}

function spark(parent, values) {
	if (!values?.some(Number.isFinite)) return;
	const graph = element(parent, "div", "", "dx-spark");
	graph.setAttribute("aria-hidden", "true");
	const scale = Math.max(1, ...values.filter(Number.isFinite).map(Math.abs));
	for (const value of values) {
		const column = element(graph, "span");
		if (Number.isFinite(value)) {
			column.style.setProperty("--size", Math.abs(value) * 100 / scale + "%");
			column.className = value < 0 ? "debit" : "credit";
			column.title = format_number(value);
		}
	}
	return graph;
}

export const insights = { employeeLabel, empty, register, el: element, button, link, avatar, bar, spark };
