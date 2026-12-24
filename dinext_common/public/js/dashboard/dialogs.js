import { catalogExcludedKinds, delta, fitsContent, mobileQuery } from "./layout.mjs";
import { button, element, skeleton } from "./render";
import { showSourceSettings } from "./source_settings";

// Bootstrap stores just one scrollbar compensation per element. A second modal
// overwrites it, so keep the Desk and first modal states for the whole stack.
let dialogStack;

function captureScroll() {
	const { body } = document;
	const modalOpen = body.classList.contains("modal-open");
	const { overflowX, overflowY, paddingRight } = body.style;
	const offsets = Array.from(
		document.querySelectorAll(".fixed-top, .fixed-bottom, .is-fixed, .sticky-top"),
		(el) => {
			const saved = { paddingRight: el.style.paddingRight };
			if (el.matches(".sticky-top")) saved.marginRight = el.style.marginRight;
			return [el.style, saved];
		}
	);
	return () => {
		body.classList.toggle("modal-open", modalOpen);
		Object.assign(body.style, { overflowX, overflowY, paddingRight });
		for (const [style, saved] of offsets) Object.assign(style, saved);
	};
}

// Desk retains dialogs for reuse. These dialogs belong to just one edit or preview.
export function transientDialog(options) {
	const dialog = new frappe.ui.Dialog(options);
	dialog.$wrapper
		.addClass("dx-dashboard-dialog")
		.one("show.bs.modal", () => {
			if (!dialogStack) {
				dialogStack = { count: 0, restorePage: captureScroll() };
			} else {
				// Undo the second compensation before the first frame of the opening animation.
				dialogStack.restoreParent ??= captureScroll();
				queueMicrotask(dialogStack.restoreParent);
			}
			dialogStack.count++;
		})
		.on("keydown", (event) => {
			// Bootstrap closes the child. Desk would handle the same Escape on its parent.
			if (event.key === "Escape" && dialogStack.count > 1) event.stopPropagation();
		})
		.one("hide.bs.modal", () => {
			// Frappe unlocks the body before the closing animation starts.
			if (dialogStack.count > 1) dialogStack.restoreParent();
		})
		.one("hidden.bs.modal", () => {
			dialog.$wrapper.remove();
			if (--dialogStack.count) dialogStack.restoreParent();
			else {
				dialogStack.restorePage();
				dialogStack = null;
			}
		});
	return dialog;
}

const select = (fieldname, label, options) => ({
	fieldname,
	label: __(label),
	fieldtype: "Select",
	options: options.map((value) => ({
		value,
		label: value === "normal" ? __("Normal", null, "Density") : value ? __(frappe.unscrub(value)) : "",
	})),
});
const field = (fieldname, label, fieldtype = "Data", props = {}) => ({
	fieldname,
	label: __(label),
	fieldtype,
	...props,
});
const roleField = (props = {}) =>
	field("roles", "Roles", "MultiSelectList", {
		get_data: (txt) => frappe.db.get_link_options("Role", txt),
		...props,
	});

function linkedChoices(df, selected) {
	const search = (txt, filters, page_length) =>
		frappe.call({
			method: "frappe.desk.search.search_link",
			type: "GET",
			args: { doctype: df.options, txt, filters, page_length },
			silent: true,
		}).then(({ message }) => message || [], () => []);
	const filters = df.filters || {};
	let selectedOptions;
	return async (txt) => {
		selectedOptions ??= selected.length
			? search("", { ...filters, name: ["in", selected] }, selected.length)
			: [];
		const [saved, found] = await Promise.all([selectedOptions, search(txt, filters, 20)]);
		const entries = new Map(selected.map((value) => [value, { value }]));
		for (const item of [...saved, ...found]) entries.set(item.value, item);
		return Array.from(entries.values(), ({ value, label, description }) => ({
			value,
			label: frappe.utils.escape_html(label || __(value, null, df.translation_context)),
			description: frappe.utils.escape_html(description || ""),
		}));
	};
}

// Each source owns its FilterGroup so changing one DocType never reuses another's filters.
function listSources(host, initial) {
	const rows = new Set();
	const add = (source = {}) => {
		const panel = $("<div class='border rounded p-3 mb-2'>").appendTo(host);
		const inputs = $("<div class='d-flex align-items-center'>").appendTo(panel);
		const area = $("<div>").appendTo(panel);
		const state = { doctype: source.doctype };
		rows.add(state);
		const refresh = () => {
			const dt = state.control.get_value();
			if (dt === state.doctype && state.group) return;
			state.doctype = dt;
			state.group = null;
			area.empty();
			if (!dt) return;
			frappe.model.with_doctype(dt, () => {
				if (!rows.has(state) || state.doctype !== dt || state.group) return;
				state.group = new frappe.ui.FilterGroup({
					parent: area,
					doctype: dt,
					on_change: () => {},
				});
				if (dt === source.doctype && source.filters?.length)
					state.group.add_filters_to_filter_group(
						source.filters.map((filter) =>
							filter.length === 3 ? [dt, ...filter] : filter
						)
					);
			});
		};
		state.control = frappe.ui.form.make_control({
			parent: $("<div class='flex-grow-1 mr-3'>").appendTo(inputs),
			df: {
				fieldname: "document_type",
				fieldtype: "Link",
				options: "DocType",
				label: __("DocType"),
				get_query: () => ({ filters: { istable: 0, issingle: 0 } }),
				onchange: refresh,
			},
			render_input: true,
		});
		state.enabled = frappe.ui.form.make_control({
			parent: $("<div class='mr-3'>").appendTo(inputs),
			df: { fieldname: "enabled", fieldtype: "Check", label: __("Enabled") },
			render_input: true,
		});
		state.enabled.set_value(Number(source.enabled !== false));
		inputs.append(
			button(
				"Remove",
				() => {
					rows.delete(state);
					panel.remove();
				},
				"es-line-delete"
			)
		);
		if (source.doctype) state.control.set_value(source.doctype).then(refresh);
	};
	const container = host;
	host = $("<div>").appendTo(container);
	initial.forEach(add);
	container.append(button("Add DocType", () => add(), "es-line-add"));
	return () => {
		if (!rows.size || Array.from(rows).some((r) => !r.group))
			frappe.throw(__("Select a DocType for each source."));
		return Array.from(rows, (r) => ({
			doctype: r.doctype,
			filters: r.group.get_filters(),
			enabled: Boolean(Number(r.enabled.get_value())),
		}));
	};
}

export function configure(
	editor,
	row,
	callback,
	{ preset = false, catalogDialog, primaryActionLabel } = {}
) {
	const kind = row.kind;
	const type = editor.result.types[kind] || {};
	const layoutLocked = editor.result.restrictions.lock_layout;
	const heightMode = !preset && !layoutLocked && kind !== "spacer";
	const appearance = editor.result.appearance;
	const shared = editor.shared && !preset;
	const manageVisibility = shared && kind !== "section" && (!type.shared_settings || type.can_configure);
	const multiple =
		!row.unavailable && ["assigned", "attention", "liked"].includes(kind) &&
		(row.list_sources || (shared && !row.ref));
	const targetType = multiple
		? null
		: type.target_doctype ||
		  (["quick_list", "assigned", "liked", "create", "attention"].includes(kind)
				? "DocType"
				: null);
	const fields = [
		field("title", "Title", "Data", { placeholder: type.defaults?.title }),
		field("description", "Description", "Small Text"),
	];
	const initial = { ...row };
	if (manageVisibility) {
		initial.disabled = Boolean(row.disabled ?? type.shared_settings);
		initial.roles = row.roles || [];
		fields.push(
			field("disabled", "Disabled", "Check"),
			roleField({ description: __("Leave empty to use the Workspace permissions.") })
		);
	}
	if (manageVisibility && row.legacy_roles?.length) {
		fields.push(field("legacy_audience", "Previous Audience", "Small Text", {
			read_only: 1,
			default: row.legacy_roles.join(", "),
			description: __("The viewer must also have one of these roles. Changing Roles replaces this restriction."),
		}));
	}
	let readSources;
	const custom = row.unavailable || (type.shared_settings && !manageVisibility) ? [] : type.fields || [];
	let dialog;
	let group;
	const filterable =
		!multiple && ["assigned", "attention", "liked", "quick_list", "shortcut"].includes(kind);
	const filters = () => {
		if (!dialog || !filterable) return;
		const doctype = dialog.get_value("target");
		const container = dialog.get_field("filter_area").$wrapper.empty();
		group = null;
		if (!doctype || (kind === "shortcut" && dialog.get_value("target_type") !== "DocType"))
			return;
		frappe.model.with_doctype(doctype, () => {
			if (dialog.get_value("target") !== doctype) return;
			group = new frappe.ui.FilterGroup({ parent: container, doctype, on_change: () => {} });
			if (row.filters && row.target === doctype)
				group.add_filters_to_filter_group(JSON.parse(row.filters));
		});
	};
	const sourceTypes = [
		"navigation",
		"shortcut",
		"card",
		"header",
		"paragraph",
		...(targetType ? [kind] : []),
	];
	const canChangeSource = !row.unavailable && row.ref && !row.target && sourceTypes.includes(kind);
	if (row.source_settings) fields.push(field("current_source", "", "HTML"));
	if (canChangeSource) {
		fields.push(
			field("change_source", "Change Source", "Check", {
				description: __("Keep the original source unless you select a new one."),
			})
		);
	}
	const sourceStart = fields.length;
	if (!row.unavailable && (!row.ref || row.target || sourceTypes.includes(kind))) {
		if (["navigation", "shortcut"].includes(kind)) {
			initial.target_type ||= "DocType";
			fields.push({
				...select("target_type", "Type", [
					"DocType",
					"Workspace",
					"Report",
					"Page",
					"URL",
				]),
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
		if (targetType)
			fields.push(
				field("target", "Target", "Link", {
					options: targetType,
					reqd: 1,
					onchange: filters,
				})
			);
		if (filterable) fields.push(field("filter_area", "Filters", "HTML"));
		if (kind === "card")
			fields.push(
				field("links", "Links", "Small Text", {
					reqd: 1,
					description: __(
						"One link per line. Use DocType|Task|Tasks, Report|Name or Page|Name."
					),
				})
			);
		if (["header", "paragraph"].includes(kind))
			fields.push(field("text", "Text", "Small Text"));
	}
	if (canChangeSource) {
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
	if (multiple) {
		fields.push(field("sources_area", "Document Types", "HTML"));
		initial.list_sources = row.list_sources || [
			{
				doctype: row.target,
				filters: JSON.parse(row.filters || "[]"),
				enabled: true,
			},
		];
	}
	if (kind === "section" && !layoutLocked) {
		fields.push(field("columns", "Columns", "Int"));
		const spacing = field("spacing", "Card Spacing", "Select", {
			options: [
				{ value: "inherit", label: shared || !row.id ? __("Use Theme Spacing") : __("Inherit Spacing") },
				{ value: "compact", label: __("Compact") },
				{ value: "normal", label: __("Normal", null, "Card Spacing") },
				{ value: "spacious", label: __("Spacious") },
			],
		});
		initial.spacing = row.inherit_spacing ? "inherit" : row.spacing || "inherit";
		fields.push(spacing);
	}
	if (custom.length) {
		const options = JSON.parse(row.options || "{}");
		for (const df of custom) {
			const key = "provider_" + df.fieldname;
			const control = { ...df, fieldname: key };
			let value = options[df.fieldname] ?? df.default;
			if (df.fieldtype === "MultiSelectList") {
				control.placeholder ??= __("Select");
				if (typeof df.options === "string") {
					const legacy = df.legacy_option && options[df.legacy_option];
					if (value == null && typeof legacy === "string") value = [legacy];
					// Link names cannot contain markup. Saved options can also come from an import.
					value = Array.isArray(value)
						? value.filter((name) => typeof name === "string" && !/[<>]/.test(name))
						: [];
					control.get_data = linkedChoices(df, value);
				}
			}
			fields.push(control);
			initial[key] = value;
		}
	}
	if (!preset && !layoutLocked) {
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
			{ fieldtype: "Column Break" }
		);
		if (heightMode) {
			initial.auto_height = fitsContent(
				row,
				editor.result.mobile_fit_content && window.matchMedia(mobileQuery).matches
			);
			fields.push(field("auto_height", "Fit Height to Content", "Check"));
		}
		fields.push(
			field("h", "Height", "Int", heightMode ? { depends_on: "eval:!doc.auto_height" } : {}),
			field("y", "Row", "Int")
		);
	}
	fields.push(
		field("style", "Appearance", "Section Break"),
		field("icon", "Icon", "Icon"),
		select("accent", "Accent", appearance.accent),
		select("background", "Background", appearance.background),
		{ fieldtype: "Column Break" },
		select("border", "Border", appearance.border),
		select("density", "Density", appearance.density),
		select("align", "Alignment", appearance.align)
	);
	for (const df of fields) {
		if (df.fieldname && initial[df.fieldname] != null) df.default = initial[df.fieldname];
		if (df.fieldtype === "Select" && Array.isArray(df.options)) {
			df.options = df.options.map((option) => {
				if (option?.value !== "" || option.label) return option;
				// Desk can stringify an option whose label and value are both empty.
				return option.disabled || option.selected ? { ...option, label: __("Select") } : "";
			});
		}
	}
	dialog = transientDialog({
		title: __(type.label || row.title || kind),
		fields,
		size: "large",
		primary_action_label: primaryActionLabel || (catalogDialog ? __("Add Widget") : __("Apply")),
		on_page_show() {
			// Frappe focuses the title when the opening animation ends.
			if (multiple) {
				readSources = listSources(dialog.get_field("sources_area").$wrapper, initial.list_sources);
			}
		},
		primary_action: async (values) => {
			delete values.legacy_audience;
			const keepSource = canChangeSource && !Number(values.change_source);
			if (keepSource) {
				for (const key of [
					"target",
					"target_type",
					"destination",
					"filters",
					"links",
					"text",
					"view",
				])
					delete values[key];
			}
			if (values.target_type === "URL") values.target = values.destination;
			delete values.change_source;
			delete values.destination;
			if (!keepSource && group) {
				const value = JSON.stringify(group.get_filters());
				if (value !== "[]" || row.filters) values.filters = value;
			}
			if (custom.length) {
				const options = {};
				for (const df of custom) {
					const key = "provider_" + df.fieldname;
					options[df.fieldname] = df.fieldtype === "MultiSelectList"
						? dialog.get_value(key)
						: values[key];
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
			if (heightMode) {
				values.auto_height = Boolean(dialog.get_value("auto_height"));
				if (values.auto_height) delete values.h;
			}
			if (manageVisibility) {
				values.disabled = Boolean(Number(values.disabled));
				values.roles = values.roles || [];
				if (JSON.stringify(values.roles) === JSON.stringify(initial.roles))
					delete values.roles;
			}
			if (!keepSource && readSources) {
				const sources = readSources();
				if (JSON.stringify(row.list_sources) !== JSON.stringify(sources)) {
					values.list_sources = sources;
					if (row.target) Object.assign(values, { target: null, filters: null });
				}
			}
			// Dialog omits empty fields. Persist an explicit reset to the theme default.
			for (const key of Object.keys(appearance)) {
				if (key !== "spacing") values[key] ??= "";
			}
			const diff = delta({ ...initial, target: row.target }, values);
			if (diff.spacing === "inherit") diff.spacing = null;
			if (heightMode && "h" in diff) diff.auto_height = false;
			if (values.target && values.target_type && !row.target_type)
				diff.target_type = values.target_type;
			if ("parent" in diff && !catalogDialog) Object.assign(diff, { x: null, y: null });
			await callback(diff);
			dialog.hide();
			catalogDialog?.hide();
		},
	});
	if (row.source_settings)
		showSourceSettings(dialog.get_field("current_source"), row.source_settings);
	dialog.show();
	for (const df of custom) {
		if (df.fieldtype !== "MultiSelectList" || typeof df.options !== "string") continue;
		const control = dialog.get_field("provider_" + df.fieldname);
		if (control.get_value().length) control.set_options().then(() => control.update_status());
	}
	filters();
}

// Only mount the visible rows. Keyboard focus is retained while tabbing into the overscan.
function windowedCatalog(host, card) {
	const list = element("div", "dx-window");
	let entries = [];
	let start = -1;
	let columns = 0;
	let rowHeight = 0;
	const draw = (force = false) => {
		if (!host.clientWidth || !entries.length) return;
		const nextColumns = Math.max(1, Math.floor(host.clientWidth / 240));
		const nextHeight = Math.ceil(
			parseFloat(getComputedStyle(list).getPropertyValue("--dx-row-height")) *
				parseFloat(getComputedStyle(document.documentElement).fontSize)
		);
		const first = Math.max(0, Math.floor(host.scrollTop / nextHeight) - 2);
		if (!force && first === start && columns === nextColumns && rowHeight === nextHeight)
			return;
		start = first;
		columns = nextColumns;
		rowHeight = nextHeight;
		const last = first + Math.ceil(host.clientHeight / rowHeight) + 5;
		const count = Math.ceil(entries.length / columns);
		list.style.gridTemplateColumns = "repeat(" + columns + ", minmax(0, 1fr))";
		list.style.paddingBlockStart = first * rowHeight + "px";
		list.style.paddingBlockEnd = Math.max(0, count - last) * rowHeight + "px";
		const keep = new Map([...list.children].map((el) => [Number(el.dataset.index), el]));
		let prev;
		for (let i = first * columns; i < Math.min(entries.length, last * columns); i++) {
			const node = keep.get(i) || card(entries[i]);
			node.dataset.index = i;
			if (node.previousElementSibling !== (prev || null) || !node.parentElement)
				list.insertBefore(node, prev ? prev.nextElementSibling : list.firstChild);
			prev = node;
			keep.delete(i);
		}
		for (const node of keep.values()) node.remove();
	};
	const resize = new ResizeObserver(() => draw(true));
	resize.observe(host);
	host.onscroll = () => draw();
	return {
		show(items) {
			entries = items;
			list.replaceChildren();
			host.replaceChildren(
				items.length ? list : element("p", "text-muted", __("No results found"))
			);
			host.scrollTop = 0;
			draw(true);
		},
		destroy() {
			resize.disconnect();
			host.onscroll = null;
		},
	};
}

export function catalog(editor, parent) {
	const types = Object.entries(editor.result.types)
		.filter(([kind]) => editor.canAddKind(kind))
		.map(([kind, spec]) => {
			// The default title is translated for each viewer until an editor supplies a title.
			const { title, ...defaults } = spec.defaults ?? {};
			return {
				...spec,
				title: title ?? __(spec.label),
				category: __("Create New"),
				kind,
				definition: { ...defaults, kind },
				generic: true,
			};
		});
	const dialog = transientDialog({
		title: __("Widget Catalog"),
		size: "large",
		fields: [
			field("search", "Search"),
			{ fieldtype: "Column Break" },
			field("kind", "Type", "Select"),
			{ fieldtype: "Column Break" },
			field("category", "Category", "Select"),
			{ fieldtype: "Section Break" },
			field("workspace", "Workspace", "Select", {
				options: [
					{ value: "", label: __("Widget Catalog") },
					...frappe.workspace.all_pages
						.filter((page) => !editor.shared || page.public)
						.map((page) => ({
							value: page.name,
							label: __(page.title),
						})),
				],
			}),
			{ fieldtype: "Column Break" },
			field("app", "Application", "Select"),
			{ fieldtype: "Column Break" },
			field("module", "Module", "Select"),
			{ fieldtype: "Section Break" },
			field("entries", "", "HTML"),
		],
	});
	const host = dialog.get_field("entries").$wrapper[0];
	host.classList.add("dx-catalog");
	const label = (kind) => __(editor.result.types[kind]?.label || kind);
	const cards = windowedCatalog(host, (entry) => {
		const card = element("div", "dx-card");
		card.dataset.kind = entry.kind;
		const info = [entry.category, entry.module || entry.app].filter(Boolean).join(" · ");
		const kind = label(entry.kind);
		const target = entry.definition.target;
		const detail = target && target !== entry.title ? target : kind;
		card.append(
			element("small", "text-muted ellipsis", info),
			element("strong", "", entry.title),
			element(
				"p",
				"text-muted",
				entry.description || (![entry.title, entry.category].includes(detail) && detail)
			)
		);
		card.title = [entry.title, entry.description, info].filter(Boolean).join("\n");
		const actions = element("div", "dx-actions");
		if (!entry.generic) {
			const add = button("Add", async () => {
				add.disabled = true;
				try {
					await editor.insert(entry, parent);
					dialog.hide();
				} finally {
					add.disabled = false;
				}
			});
			add.classList.replace("btn-default", "btn-primary");
			actions.append(
				add,
				button("Preview", () => editor.preview(entry.definition), "es-line-preview")
			);
		}
		actions.append(button("Configure", () => editor.add(entry, parent, dialog)));
		if (entry.edit)
			actions.append(button("Edit", () => editor.editPreset(entry, dialog), "es-line-edit"));
		card.append(actions);
		return card;
	});
	let all = [];
	let loading = false;
	let sequence = 0;
	const keys = ["kind", "category", "app", "module"];
	const refresh = () => {
		if (loading) return;
		const search = (dialog.get_value("search") || "").trim().toLowerCase();
		const filters = keys
			.map((key) => [key, dialog.get_value(key)])
			.filter(([, value]) => value);
		const filtered = all.filter(
			(entry) =>
				filters.every(([key, value]) => entry[key] === value) &&
				(!search ||
					[
						entry.title,
						entry.definition.target,
						entry.description,
						entry.app,
						entry.module,
						entry.category,
						entry.workspace,
						label(entry.kind),
					]
						.join(" ")
						.toLowerCase()
						.includes(search))
		);
		if (search) {
			const exact = (entry) => Number(entry.title.toLowerCase() === search);
			filtered.sort((a, b) => exact(b) - exact(a));
		}
		cards.show(filtered);
	};
	const populate = (items, preserve = false) => {
		const top = preserve ? host.scrollTop : 0;
		all = items.filter((item) => !catalogExcludedKinds.has(item.kind));
		loading = true;
		for (const key of keys) {
			const previous = preserve && dialog.get_value(key);
			const values = [...new Set(all.map((entry) => entry[key]).filter(Boolean))];
			const options = values.map((value) => ({
				value,
				label: key === "kind" ? label(value) : __(value),
			}));
			options.sort((a, b) => a.label.localeCompare(b.label));
			dialog.set_df_property(key, "options", [{ value: "", label: __("All") }, ...options]);
			dialog.set_value(key, values.includes(previous) ? previous : "");
		}
		loading = false;
		refresh();
		host.scrollTop = top;
	};
	const load = async () => {
		const token = ++sequence;
		const source = dialog.get_value("workspace");
		host.setAttribute("aria-busy", "true");
		if (source) {
			loading = true;
			host.replaceChildren(skeleton());
		} else {
			populate([...editor.records, ...types]);
		}
		try {
			const entries = await (source
				? editor.call("get_catalog", { source })
				: editor.catalogEntries());
			if (token !== sequence) return;
			populate(source ? entries : [...editor.records, ...entries, ...types], !source);
		} catch (error) {
			if (token === sequence) {
				if (source) host.replaceChildren();
				host.prepend(button("Retry", load));
			}
		} finally {
			if (token === sequence) host.removeAttribute("aria-busy");
		}
	};
	dialog.onhide = () => {
		sequence++;
		cards.destroy();
	};
	dialog.show();
	dialog.get_field("search").$input.on("input", refresh);
	for (const key of keys) dialog.get_field(key).$input.on("change", refresh);
	dialog.get_field("workspace").$input.on("change", load);
	load();
}

export function presetDialog(editor, row, callback, preset, catalogDialog) {
	const fields = [
		field("title", "Title", "Data", { reqd: 1, default: preset?.title || row.title }),
	];
	if (editor.result.publish) {
		fields.push(
			field("public", "Public", "Check", {
				default: preset?.public ?? Number(editor.shared),
				read_only: !!preset || editor.shared,
			}),
			roleField({
				depends_on: "public",
				default: preset?.roles,
			})
		);
	}
	const dialog = transientDialog({
		title: __("Save to Catalog"),
		fields,
		primary_action_label: __("Save"),
		primary_action: async (values) => {
			await callback(values);
			dialog.hide();
			catalogDialog?.hide();
		},
	});
	dialog.show();
}

export function create(page, manager) {
	const dialog = transientDialog({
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
