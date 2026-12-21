import { insights } from "./dashboard/insights";
import { View, button, element } from "./dashboard/render";
import { collect_recent_routes } from "./dashboard/navigation";
import { catalog, configure, create, presetDialog, transientDialog } from "./dashboard/dialogs";
import { stage, template } from "./dashboard/layout.mjs";
import { exportDashboard, importDashboard } from "./dashboard/transfer";

const api = dinext_common.dashboard;
const newId = () => "user-" + frappe.utils.get_random(16);

class Dashboard {
	constructor(workspace, host, add, setSidebarEditing = () => {}) {
		this.name = workspace._page.name;
		this.host = host;
		this.addMenu = add;
		this.setSidebarEditing = setSidebarEditing;
		this.open();
	}

	call(method, args = {}) {
		return api.call(method, { workspace: this.name, shared: Number(this.shared), ...args });
	}

	async open(editing = false, shared = false) {
		if (!editing) this.setSidebarEditing(false);
		this.editing = editing;
		this.shared = shared;
		this.positioning = false;
		this.patch = {};
		this.reset = false;
		this.entries = null;
		this.records = [];
		if (editing && (shared || !this.result?.restrictions.lock_add))
			this.catalogEntries().catch(() => {});
		await this.refresh(true);
	}

	async refresh(initial = false) {
		const token = (this.token = Symbol());
		this.host.setAttribute("aria-busy", "true");
		let result;
		try {
			result = await this.call("get_dashboard", {
				recent_routes: collect_recent_routes(),
				patch: this.patch,
				include_records: Number(initial && this.editing),
				include_source_settings: Number(this.editing),
				include_published_content: Number(initial && this.shared),
				reset: Number(this.reset),
			});
		} catch (error) {
			if (this.token !== token) return;
			if (this.view && !initial) throw error;
			this.setSidebarEditing(false);
			this.view?.destroy();
			this.host.replaceChildren(button("Retry", () => this.refresh(initial)));
			return;
		} finally {
			if (this.token === token) this.host.removeAttribute("aria-busy");
		}
		if (this.token !== token || !this.host.isConnected) return;
		if (initial) this.revision = result.revision;
		if (result.records) this.records = result.records;
		this.result = result;
		if (
			!this.editing &&
			result.manage &&
			new URLSearchParams(location.search).get("edit_dashboard") === "1"
		) {
			const url = new URL(location.href);
			url.searchParams.delete("edit_dashboard");
			window.history.replaceState(history.state, "", url);
			return this.open(true, true);
		}
		this.render();
	}

	render() {
		this.view?.destroy();
		this.host.replaceChildren();
		if (this.editing) this.toolbar();
		else if (!this.menu) this.setupMenu();
		this.view = new View(this, this.host, this.result, this.editing);
		this.setSidebarEditing(this.editing);
	}

	setupMenu() {
		this.menu = true;
		this.addMenu("Customize for Me", "es-line-manage", () => this.open(true));
		if (this.result.manage && this.result.public)
			this.addMenu("Edit Shared Dashboard", "es-line-edit", () => this.open(true, true));
		if ((this.result.manage && this.result.public) || this.result.can_restrict)
			this.addMenu("Workspace Settings", "es-line-settings", () =>
				frappe.set_route("Form", "Workspace", this.name)
			);
		if (this.result.manage && !this.result.managed)
			this.addMenu("Disable Dashboard", "es-line-close-circle", async () => {
				await this.call("set_enabled", { enabled: 0 });
				location.reload();
			});
		if (frappe.user.has_role("System Manager")) {
			if (this.result.manage)
				this.addMenu("Export Dashboard", "es-line-download", () => exportDashboard(this));
			this.addMenu("Import Dashboard", "es-line-upload", () => importDashboard(this));
		}
		this.addMenu("Refresh", "es-line-reload", () => this.refresh());
	}

	toolbar() {
		const bar = element("div", "dx-toolbar");
		const toolbarButton = (label, icon, callback) => {
			const control = button(label, callback, icon);
			control.append(" ", control.title);
			return control;
		};
		const save = toolbarButton("Save", "es-line-check", async () => {
			save.disabled = true;
			try {
				await this.call("save_layout", {
					patch: this.patch,
					revision: this.revision,
					reset: Number(this.reset),
				});
				await this.open();
				frappe.show_alert({ message: __("Saved"), indicator: "green" });
			} finally {
				save.disabled = false;
			}
		});
		save.className = "btn btn-primary btn-sm";
		bar.append(
			element(
				"strong",
				"mr-auto",
				this.shared ? __("Edit Shared Dashboard") : __("Customize for Me")
			)
		);
		const { lock_add, lock_layout } = this.result.restrictions;
		if (!lock_add) {
			bar.append(toolbarButton("Add Widget", "es-line-add", () => this.catalog()));
			if (!lock_layout)
				bar.append(
					toolbarButton("Add Section", "es-line-header-row", () => this.addSection())
				);
		}
		if (this.result.can_reset)
			bar.append(
				toolbarButton("Reset Dashboard", "es-line-reload", () =>
					frappe.confirm(__("Reset this layout to its defaults?"), () => {
						this.reset = true;
						this.patch = {};
						this.refresh();
					})
				)
			);
		bar.append(
			toolbarButton("Cancel", "es-line-close", () => this.open()),
			save
		);
		this.host.append(bar);
	}

	stage(id, values) {
		this.patch[id] = stage(this.patch[id], values);
	}

	async change(changes) {
		const old = { ...this.patch };
		for (const [id, values] of Object.entries(changes)) this.stage(id, values);
		try {
			await this.refresh();
		} catch (error) {
			this.patch = old;
			throw error;
		}
	}

	edit(row) {
		// Drag and resize are the only changes not yet resolved by the server.
		const current = { ...row };
		for (const key of ["x", "y", "w", "h"]) {
			const value = this.patch[row.id]?.[key];
			if (value != null) current[key] = value;
		}
		configure(this, current, (values) => this.change({ [row.id]: values }));
	}

	remove(row) {
		const changes = {};
		for (const item of this.result.widgets) {
			if (item.id !== row.id && item.parent !== row.id) continue;
			changes[item.id] = item.changed && !item.can_reset ? null : { removed: true };
		}
		return this.change(changes);
	}

	resetWidget(row) {
		return this.change({ [row.id]: null });
	}

	canAddKind(kind) {
		return this.shared || !this.result.types[kind]?.shared_settings;
	}

	duplicate(row) {
		const id = newId();
		const copy = (item) => {
			const settings = { ...item.settings, parent: item.parent, w: item.w, h: item.h, auto_height: item.auto_height };
			if (this.result.types[item.kind]?.shared_settings) {
				delete settings.options;
				delete settings.roles;
				delete settings.disabled;
			}
			return template(settings, !this.result.restrictions.lock_layout);
		};
		const changes = { [id]: copy(row) };
		for (const child of this.result.widgets.filter((item) => item.parent === row.id)) {
			if (this.canAddKind(child.kind)) changes[newId()] = { ...copy(child), parent: id };
		}
		return this.change(changes);
	}

	catalogEntries() {
		// Share a single in-flight request within this edit session.
		if (!this.entries) {
			const request = this.call("get_catalog", { include_records: 0 });
			this.entries = request;
			request.catch(() => {
				if (this.entries === request) this.entries = null;
			});
		}
		return this.entries;
	}

	insert(entry, parent) {
		const definition = { ...entry.definition, parent: entry.kind === "section" ? "" : parent };
		return this.change({
			[newId()]: this.result.restrictions.lock_layout ? template(definition) : definition,
		});
	}

	catalog(parent = "") {
		return catalog(this, parent);
	}

	addSection() {
		const kind = "section";
		configure(
			this,
			{ kind },
			(values) => this.insert({ kind, definition: { kind, ...values } }, ""),
			{ primaryActionLabel: __("Add Section") }
		);
	}

	async resolve(definition, includeSourceSettings = false) {
		return this.call("preview_widget", {
			definition,
			recent_routes: collect_recent_routes(),
			include_source_settings: Number(includeSourceSettings),
		});
	}

	async preview(definition) {
		const row = await this.resolve(definition);
		let view;
		const dialog = transientDialog({
			title: __("Preview"),
			fields: [{ fieldname: "preview", fieldtype: "HTML" }],
			on_page_show: () => {
				view = new View(
					this,
					dialog.get_field("preview").$wrapper[0],
					{ ...this.result, widgets: [{ ...row, parent: "", w: 12, id: newId() }] },
					false
				);
			},
			onhide: () => view?.destroy(),
		});
		dialog.show();
	}

	async add(entry, parent, dialog) {
		const def = entry.definition;
		const resolved = entry.generic ? { kind: def.kind } : await this.resolve(def, true);
		if (resolved.kind === "section") parent = "";
		configure(
			this,
			{ ...resolved, parent },
			(values) =>
				this.insert(
					{ ...entry, definition: { ...def, ...values } },
					values.parent ?? parent
				),
			{ catalogDialog: dialog }
		);
	}

	async savePreset(row, preset, dialog) {
		const config = template(row.settings?.ref ? row.settings : row);
		if (this.result.restrictions.lock_layout) delete config.columns;
		delete config.preset;
		delete config.roles;
		delete config.disabled;
		if (this.result.types[row.kind]?.shared_settings) delete config.options;
		presetDialog(
			this,
			row,
			async (values) => {
				const key = await api.call("save_preset", {
					workspace: this.name,
					definition: config,
					...values,
					revision: preset?.revision,
					preset: row.preset && preset ? row.preset : undefined,
				});
				this.entries = null;
				if (!preset && !this.result.types[row.kind]?.shared_settings) {
					// Link this instance and let all of its unmodified fields follow the new preset.
					await this.change({
						[row.id]: {
							preset: key,
							...Object.fromEntries(Object.keys(config).map((k) => [k, null])),
						},
					});
				} else await this.refresh();
				frappe.show_alert({ message: __("Saved"), indicator: "green" });
			},
			preset,
			dialog
		);
	}

	async editPreset(entry, dialog) {
		const row = await this.resolve(entry.definition, true);
		configure(
			this,
			row,
			(values) => this.savePreset({ ...row, ...values, settings: null }, entry.edit, dialog),
			{ preset: true }
		);
	}

	destroy() {
		this.token = null;
		this.setSidebarEditing(false);
		this.view?.destroy();
		this.host.remove();
	}
}

// Existing third-party workspaces can retain a reference to a stock navigation block.
async function embed(root, workspace) {
	const style = document.createElement("link");
	style.rel = "stylesheet";
	style.href = frappe.assets.bundled_asset("dinext-dashboard.bundle.css");
	root.append(style);
	const result = await api.call("get_dashboard", {
		workspace,
		recent_routes: collect_recent_routes(),
	});
	if (!root.host.isConnected) return;
	result.widgets = result.widgets.filter(
		(row) => row.source === workspace && row.ref && !row.ref.startsWith("native-")
	);
	new View({ name: workspace }, root, result, false);
}

Object.assign(api, { Dashboard, create, embed, insights });
