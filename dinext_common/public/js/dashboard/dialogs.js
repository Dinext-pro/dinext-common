import { delta } from "./layout.mjs";
import { button, element } from "./render";

const targets = {
	chart: "Dashboard Chart",
	number_card: "Number Card",
	custom_block: "Custom HTML Block",
	onboarding: "Module Onboarding",
	quick_list: "DocType",
	assigned: "DocType",
	liked: "DocType",
	create: "DocType",
	attention: "DocType",
};
const colors = ["", "blue", "green", "red", "yellow", "orange", "purple", "gray", "pink", "cyan"];
const select = (fieldname, label, options) => ({
	fieldname,
	label: __(label),
	fieldtype: "Select",
	options: options.map((value) => ({ value, label: value ? __(frappe.unscrub(value)) : "" })),
});
const field = (fieldname, label, fieldtype = "Data", props = {}) => ({
	fieldname,
	label: __(label),
	fieldtype,
	...props,
});

export function configure(editor, row, callback, { preset = false, adding = false } = {}) {
	const kind = row.kind;
	const type = editor.result.types[kind];
	const fields = [field("title", "Title"), field("description", "Description", "Small Text")];
	const initial = { ...row };
	const custom = type.fields || [];
	let dialog;
	let group;
	const filterable = ["assigned", "attention", "liked", "quick_list", "shortcut"].includes(kind);
	const filters = () => {
		if (!dialog || !filterable) return;
		const doctype = dialog.get_value("target");
		const container = dialog.get_field("filter_area").$wrapper.empty();
		group = null;
		if (!doctype || (kind === "shortcut" && dialog.get_value("target_type") !== "DocType")) return;
		frappe.model.with_doctype(doctype, () => {
			if (dialog.get_value("target") !== doctype) return;
			group = new frappe.ui.FilterGroup({ parent: container, doctype, on_change: () => {} });
			if (row.filters && row.target === doctype)
				group.add_filters_to_filter_group(JSON.parse(row.filters));
		});
	};
	const sourceTypes = ["navigation", "shortcut", "card", "header", "paragraph", ...Object.keys(targets)];
	if (row.ref && !row.target && sourceTypes.includes(kind)) {
		fields.push(
			field("change_source", "Change Source", "Check", {
				description: __("Keep the original source unless you select a new one."),
			})
		);
	}
	const sourceStart = fields.length;
	if (!row.ref || row.target || sourceTypes.includes(kind)) {
		if (["navigation", "shortcut"].includes(kind)) {
			initial.target_type ||= "DocType";
			fields.push({
				...select("target_type", "Type", ["DocType", "Workspace", "Report", "Page", "URL"]),
				onchange: () => dialog?.set_value("target", ""),
			});
			fields.push(
				field("target", "Target", "Dynamic Link", {
					options: "target_type",
					depends_on: "eval:doc.target_type!='URL'",
					onchange: filters,
				}),
				field("destination", "URL", "Data", { depends_on: "eval:doc.target_type=='URL'" })
			);
			if (row.target_type === "URL") {
				initial.destination = row.target;
				delete initial.target;
			}
			if (kind === "shortcut")
				fields.push({
					...select("view", "View", [
						"List",
						"Tree",
						"Calendar",
						"Report Builder",
						"Dashboard",
						"Kanban",
						"New",
					]),
					depends_on: "eval:doc.target_type=='DocType'",
				});
		}
		if (targets[kind])
			fields.push(
				field("target", "Target", "Link", { options: targets[kind], reqd: 1, onchange: filters })
			);
		if (filterable) fields.push(field("filter_area", "Filters", "HTML"));
		if (kind === "card")
			fields.push(
				field("links", "Links", "Small Text", {
					reqd: 1,
					description: __("One link per line. Use DocType|Task|Tasks, Report|Name or Page|Name."),
				})
			);
		if (["header", "paragraph"].includes(kind)) fields.push(field("text", "Text", "Small Text"));
	}
	if (fields.some((df) => df.fieldname === "change_source")) {
		for (const df of fields.slice(sourceStart)) {
			const depends = df.depends_on?.replace(/^eval:/, "") || "true";
			df.depends_on = "eval:doc.change_source && (" + depends + ")";
			if (df.reqd) {
				df.mandatory_depends_on = "change_source";
				df.reqd = 0;
			}
		}
	}
	if (["attention", "assigned", "liked", "recent", "frequent"].includes(kind)) {
		fields.push(field("limit", "Limit", "Int"));
	}
	if (kind === "section") fields.push(field("columns", "Columns", "Int"));
	if (custom.length) {
		const options = JSON.parse(row.options || "{}");
		for (const df of custom) {
			fields.push({ ...df, fieldname: "provider_" + df.fieldname });
			initial["provider_" + df.fieldname] = options[df.fieldname] ?? df.default;
		}
	}
	if (!preset) {
		fields.push(field("layout", "Layout", "Section Break"));
		if (kind !== "section") {
			const sections = editor.result.widgets.filter((w) => w.kind === "section");
			fields.push(
				field("parent", "Section", "Select", {
					options: [
						{ label: __("Page"), value: "" },
						...sections.map((w) => ({ label: w.title, value: w.id })),
					],
				})
			);
		}
		fields.push(
			field("w", "Width", "Int"),
			field("x", "Column", "Int"),
			{ fieldtype: "Column Break" },
			field("h", "Height", "Int"),
			field("y", "Row", "Int")
		);
	}
	fields.push(
		field("style", "Appearance", "Section Break"),
		field("icon", "Icon", "Icon"),
		select("accent", "Accent", colors),
		select("background", "Background", colors),
		{ fieldtype: "Column Break" },
		select("border", "Border", ["", "none", "line", "accent"]),
		select("density", "Density", ["", "compact", "normal", "spacious"]),
		select("align", "Alignment", ["", "left", "center", "right"])
	);
	for (const df of fields) {
		if (df.fieldname && initial[df.fieldname] != null) df.default = initial[df.fieldname];
	}
	dialog = new frappe.ui.Dialog({
		title: __(type.label),
		fields,
		size: "large",
		primary_action_label: adding ? __("Add Widget") : __("Apply"),
		primary_action: async (values) => {
			if (row.ref && !row.target && !values.change_source) {
				for (const key of ["target", "target_type", "destination", "links", "text", "view"])
					delete values[key];
			}
			if (values.target_type === "URL") values.target = values.destination;
			delete values.change_source;
			delete values.destination;
			if (group) {
				const value = JSON.stringify(group.get_filters());
				if (value !== "[]" || row.filters) values.filters = value;
			}
			if (custom.length) {
				const options = {};
				for (const df of custom) {
					const key = "provider_" + df.fieldname;
					options[df.fieldname] = values[key];
					delete values[key];
				}
				values.options = JSON.stringify(options);
			}
			for (const key of ["w", "h", "limit", "columns", "x", "y"]) {
				if (
					values[key] == null ||
					(!values[key] && !initial[key] && !dialog.get_field(key)?.$input?.val())
				)
					delete values[key];
			}
			const diff = delta({ ...initial, target: row.target }, values);
			if (values.target && values.target_type && !row.target_type)
				diff.target_type = values.target_type;
			if ("parent" in diff && !adding) Object.assign(diff, { x: null, y: null });
			await callback(diff);
			dialog.hide();
		},
	});
	dialog.show();
	filters();
}

export async function catalog(editor, parent) {
	const entries = await editor.call("get_catalog");
	const types = Object.entries(editor.result.types).map(([kind, spec]) => ({
		...spec,
		title: __(spec.label),
		category: __(spec.category || "Application"),
		kind,
		definition: { kind },
	}));
	let all = [...types, ...entries];
	const distinct = (key) => ["", ...new Set(all.map((entry) => entry[key]).filter(Boolean))];
	const dialog = new frappe.ui.Dialog({
		title: __("Widget Catalog"),
		size: "large",
		fields: [
			field("search", "Search"),
			{ fieldtype: "Column Break" },
			select("category", "Category", distinct("category")),
			{ fieldtype: "Column Break" },
			select("app", "Application", distinct("app")),
			{ fieldtype: "Section Break" },
			field("workspace", "Workspace", "Select", {
				options: [
					{ value: "", label: __("Widget Catalog") },
					...frappe.workspace.all_pages.map((page) => ({
						value: page.name,
						label: __(page.title),
					})),
				],
			}),
			field("entries", "", "HTML"),
		],
	});
	const host = dialog.get_field("entries").$wrapper[0];
	host.classList.add("dx-catalog");
	const refresh = () => {
		host.replaceChildren();
		const search = (dialog.get_value("search") || "").toLowerCase();
		for (const entry of all) {
			if (["category", "app"].some((k) => dialog.get_value(k) && dialog.get_value(k) !== entry[k]))
				continue;
			if (
				![entry.title, entry.description, entry.app, entry.category]
					.join(" ")
					.toLowerCase()
					.includes(search)
			)
				continue;
			const card = element("div", "dx-card");
			card.append(
				element("small", "text-muted", [entry.category, entry.app].filter(Boolean).join(" · ")),
				element("strong", "", entry.title),
				element("p", "text-muted", entry.description || editor.result.types[entry.kind]?.label)
			);
			const actions = element("div", "dx-actions");
			actions.append(
				button("Configure", async () => {
					await editor.add(entry, parent, dialog);
				})
			);
			if (entry.definition.ref || entry.definition.preset) {
				actions.append(button("Preview", () => editor.preview(entry.definition)));
			}
			if (entry.edit) actions.append(button("Edit", () => editor.editPreset(entry, dialog)));
			card.append(actions);
			host.append(card);
		}
		if (!host.childElementCount) host.append(element("p", "text-muted", __("No results found")));
	};
	dialog.show();
	dialog.$wrapper.on("input", "input", refresh).on("change", "select", refresh);
	dialog.get_field("workspace").$input.on("change", async () => {
		const source = dialog.get_value("workspace");
		const result = source ? await editor.call("get_catalog", { source }) : [...types, ...entries];
		if (dialog.get_value("workspace") !== source) return;
		all = result;
		for (const key of ["app", "category"]) {
			dialog.set_df_property(key, "options", distinct(key));
			dialog.set_value(key, "");
		}
		refresh();
	});
	refresh();
}

export function presetDialog(editor, row, callback, preset) {
	const fields = [field("title", "Title", "Data", { reqd: 1, default: preset?.title || row.title })];
	if (editor.result.publish) {
		fields.push(
			field("public", "Public", "Check", {
				default: preset?.public ?? Number(editor.shared),
				read_only: !!preset || editor.shared,
			}),
			field("roles", "Roles", "MultiSelectList", {
				depends_on: "public",
				default: preset?.roles,
				get_data: (txt) => frappe.db.get_link_options("Role", txt),
			})
		);
	}
	const dialog = new frappe.ui.Dialog({
		title: __("Save to Catalog"),
		fields,
		primary_action_label: __("Save"),
		primary_action: async (values) => {
			await callback(values);
			dialog.hide();
		},
	});
	dialog.show();
}

export function create(page, manager) {
	const dialog = new frappe.ui.Dialog({
		title: __("New Dashboard"),
		fields: [
			field("title", "Title", "Data", { reqd: 1 }),
			field("icon", "Icon", "Icon"),
			field("copy", "Copy Current Workspace", "Check"),
			field("public", "Public", "Check", { hidden: !manager }),
		],
		primary_action_label: __("Create"),
		primary_action: async ({ title, icon, public: shared, copy }) => {
			const result = await dinext_common.dashboard.call("create_dashboard", {
				title,
				icon,
				public: shared,
				source: copy ? page.name : undefined,
			});
			location.assign(
				"/app/" +
					(result.public ? "" : "private/") +
					encodeURIComponent(frappe.router.slug(result.title))
			);
		},
	});
	dialog.show();
}
