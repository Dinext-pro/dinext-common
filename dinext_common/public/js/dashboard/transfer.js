import { transientDialog } from "./dialogs";
import { element } from "./render";

const api = dinext_common.dashboard;
const maxSize = 2 * 1024 * 1024;

function dependencyList(host, entries, choices) {
	const list = element("div", "dx-transfer-list");
	const labels = {
		create: [__("Create"), "green"],
		reuse: [__("Use existing"), "blue"],
		missing: [__("Missing or inaccessible"), "red"],
		different: [__("Local version differs"), "orange"],
	};
	for (const item of entries) {
		const selectable = choices && item.definition;
		const line = element(selectable ? "label" : "div", "dx-transfer-row");
		if (selectable) {
			const input = element("input", "input-xs");
			input.type = "checkbox";
			input.checked = true;
			choices.set(item, input);
			line.append(input);
		}
		const label = element(
			"span",
			"dx-transfer-name",
			item.definition?.title || item.title || item.name
		);
		label.append(element("small", "d-block text-muted", __(item.doctype)));
		line.append(label);
		if (!selectable) {
			const [message, color] = labels[item.state] || [__("Reference only"), "gray"];
			line.append(element("span", "indicator-pill " + color, message));
		}
		list.append(line);
	}
	host.append(list);
}

function download(file) {
	const blob = new Blob([JSON.stringify(file)], { type: "application/json" });
	if (blob.size > maxSize) return frappe.throw(__("Dashboard files must be at most 2 MB."));
	const link = document.createElement("a");
	link.href = URL.createObjectURL(blob);
	link.download = frappe.router.slug(file.workspace.title) + ".dashboard.json";
	link.click();
	setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export async function exportDashboard(editor) {
	if (editor.editing) return frappe.msgprint(__("Save or cancel your changes first."));
	const choices = new Map();
	const dialog = transientDialog({
		title: __("Export Dashboard"),
		fields: [{ fieldtype: "HTML", fieldname: "summary" }],
		primary_action_label: __("Download JSON"),
		primary_action() {
			const dependencies = file.dependencies.map((item) =>
				choices.has(item) && !choices.get(item).checked
					? { doctype: item.doctype, name: item.name }
					: item
			);
			download({ ...file, dependencies });
			dialog.hide();
		},
	});
	const host = dialog.get_field("summary").$wrapper[0];
	host.append(element("div", "text-muted", __("Loading...")));
	dialog.get_primary_btn().prop("disabled", true);
	dialog.show();
	let file;
	try {
		file = await api.call("export_dashboard", { workspace: editor.name });
	} catch {
		dialog.hide();
		return;
	}
	host.replaceChildren(
		element("h5", "", file.workspace.title),
		element(
			"p",
			"text-muted",
			file.workspace.public
				? __(
						"Only the saved shared layout is included. Personal changes and live data stay on this site."
				  )
				: __("The saved private dashboard will remain private after import.")
		)
	);
	const entries = [...file.dependencies, ...(file.requirements || [])];
	if (entries.length) {
		host.append(element("h6", "", __("Dependencies")));
		host.append(
			element(
				"p",
				"text-muted",
				__(
					"Include selected definitions. Other dependencies must already exist on the destination site."
				)
			)
		);
		dependencyList(host, entries, choices);
	}
	dialog.get_primary_btn().prop("disabled", false);
}

export function importDashboard(editor) {
	if (editor.editing) return frappe.msgprint(__("Save or cancel your changes first."));
	let raw,
		preview,
		generation = 0;
	const dialog = transientDialog({
		title: __("Import Dashboard"),
		on_page_show() {
			input.disabled = false;
			input.focus();
		},
		fields: [
			{ fieldtype: "HTML", fieldname: "file" },
			{
				fieldtype: "Check",
				fieldname: "replace",
				label: __("Replace current dashboard"),
				hidden: !editor.result.manage,
				onchange: reset,
			},
			{
				fieldtype: "Data",
				fieldname: "new_title",
				label: __("New dashboard title"),
				depends_on: "eval:!doc.replace",
			},
			{ fieldtype: "HTML", fieldname: "summary" },
		],
		primary_action_label: __("Preview Import"),
		primary_action: proceed,
	});
	const host = dialog.get_field("summary").$wrapper[0];
	const primary = dialog.get_primary_btn();
	const input = element("input", "form-control dx-transfer-file");
	input.type = "file";
	input.disabled = true;
	input.accept = ".json,application/json";
	input.setAttribute("aria-label", __("Dashboard JSON file"));
	dialog.get_field("file").$wrapper[0].append(input);
	// The Data control also fires a debounced change after blur. Only invalidate on real input.
	dialog.get_field("new_title").$input.on("input", reset);
	input.onchange = async () => {
		raw = null;
		reset();
		const file = input.files[0];
		if (!file) return;
		if (file.size > maxSize) return frappe.msgprint(__("Dashboard files must be at most 2 MB."));
		try {
			const contents = await file.text();
			if (input.files[0] !== file) return;
			const { workspace } = JSON.parse(contents);
			if (typeof workspace?.title !== "string") throw new Error();
			raw = contents;
			await dialog.set_value("new_title", workspace.title);
			if (!dialog.get_value("replace")) dialog.get_input("new_title").focus().select();
			reset();
		} catch {
			raw = null;
			reset();
			frappe.msgprint(__("Invalid or unsupported dashboard file."));
		}
	};

	function reset() {
		generation++;
		preview = null;
		primary.text(__("Preview Import")).prop("disabled", !raw);
		host.replaceChildren();
	}
	function request() {
		return {
			workspace: editor.name,
			package: raw,
			title: dialog.get_value("new_title")?.trim(),
			replace: Number(dialog.get_value("replace") || 0),
		};
	}
	async function proceed() {
		const args = request();
		if (!args.package) return;
		if (preview?.ready) {
			if (args.replace) {
				const reviewed = preview;
				frappe.confirm(
					__(
						"Replace the current dashboard layout? Workspace roles and personal changes will be kept."
					),
					() => apply(args, reviewed)
				);
			} else await apply(args, preview);
			return;
		}
		const current = ++generation;
		primary.prop("disabled", true);
		host.replaceChildren(element("p", "text-muted", __("Checking dependencies...")));
		try {
			const result = await api.call("preview_dashboard_import", args);
			if (generation !== current) return;
			preview = result;
			host.replaceChildren(
				element("h5", "", result.title),
				element(
					"p",
					"text-muted",
					[
						result.public ? __("Shared") : __("Private"),
						__("Widgets") + " · " + result.widgets,
					].join("  ·  ")
				)
			);
			for (const issue of result.issues) host.append(element("p", "text-danger", issue));
			if (result.dependencies.some((d) => d.state === "missing"))
				host.append(
					element(
						"p",
						"text-danger",
						__("Resolve the dashboard import issues before continuing.")
					)
				);
			if (result.dependencies.some((d) => d.state === "different"))
				host.append(
					element("p", "text-warning", __("Existing records will keep their local settings."))
				);
			if (result.dependencies.length) dependencyList(host, result.dependencies);
			if (result.ready) primary.text(__("Import Dashboard"));
		} catch {
			if (generation === current) reset();
		} finally {
			if (generation === current) primary.prop("disabled", false);
		}
	}
	async function apply(args, result) {
		if (!result?.ready || preview !== result) return;
		primary.prop("disabled", true);
		try {
			const page = await api.call("import_dashboard", {
				...args,
				revision: result.revision,
				confirm: args.replace,
			});
			dialog.hide();
			location.assign(
				"/app/" +
					(page.public ? "" : "private/") +
					encodeURIComponent(frappe.router.slug(page.title))
			);
		} catch {
			reset();
		}
	}
	reset();
	dialog.show();
}
