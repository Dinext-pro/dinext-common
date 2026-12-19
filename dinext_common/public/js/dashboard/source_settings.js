import { element } from "./render";

function filterText(filters) {
	if (!filters) return __("Filter settings unavailable");
	if (!filters.length) return __("No filters");
	return filters
		.map(([field, operator, value]) =>
			[field, __(operator), Array.isArray(value) ? value.join(", ") : String(value)].join(
				" "
			)
		)
		.join("\n");
}

export function showSourceSettings(field, source) {
	const panel = element("div", "dx-source-settings border rounded p-3");
	const entries = element("dl", "mb-0");
	panel.append(element("h6", "mb-2", __("Current Source")), entries);
	const add = (label, value) => {
		if (value == null || value === "") return;
		const detail = element("dd", "");
		detail.append(value);
		entries.append(element("dt", "", __(label)), detail);
	};
	if (source.target_type) add("Type", __(source.target_type));
	if (source.record) {
		const { doctype, name } = source.record;
		const link = element("a", "text-primary", name);
		link.href = frappe.utils.get_form_link(doctype, name);
		link.target = "_blank";
		link.rel = "noopener noreferrer";
		add("Target", link);
	} else if (source.target || source.target_type) {
		add("Target", source.target || __("Source record unavailable"));
	}
	if (source.view) add("View Type", __(source.view));
	if ("filters" in source) add("Filters", filterText(source.filters));
	if ("text" in source) add("Text", source.text || __("None"));
	if (source.links?.length)
		add(
			"Links",
			source.links
				.map((link) =>
					[link.label, link.target_type && __(link.target_type), link.target]
						.filter(Boolean)
						.join(" · ")
				)
				.join("\n")
		);
	if (source.list_sources?.length)
		add(
			"Document Types",
			source.list_sources
				.map((item) =>
					[
						__(item.doctype),
						__(item.enabled ? "Enabled" : "Disabled"),
						filterText(item.filters),
					].join("\n")
				)
				.join("\n\n")
		);
	field.$wrapper.empty().append(panel);
}
