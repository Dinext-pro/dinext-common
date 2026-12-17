// The only bridge into Desk. Preserve the native sidebar, Workspace commands and Editor.js.
(() => {
	frappe.provide("dinext_common.dashboard");
	const api = dinext_common.dashboard;
	api.call = (name, args) => frappe.xcall("dinext_common.dinext_dashboard.api." + name, args);
	api.renderers = new Map();
	api.register = (name, renderer) => api.renderers.set(name, renderer);
	const bundle = () =>
		frappe.require(["dinext-dashboard.bundle.css", "dinext-dashboard.bundle.js"]);

	function connect() {
		const proto = frappe.views?.Workspace?.prototype;
		if (!proto || proto.dinext_dashboard_bridge) return;
		proto.dinext_dashboard_bridge = true;
		const prepare = proto.prepare_editorjs;
		proto.prepare_editorjs = function () {
			this.dashboard?.destroy();
			this.dashboard = null;
			const editor = this.body.find(".editor-js-container").show();
			const page = this._page;
			const enabled = page?.dinext_dashboard && this.is_read_only;
			const footer = this.body
				.children(".workspace-footer")
				.prop("hidden", Boolean(enabled));
			const add = (label, icon, action) => {
				const group = __("Dashboard");
				const title = __(label);
				const glyph = frappe.utils.icon(icon, "sm");
				this.page.add_inner_button(title, action, group)?.prepend(glyph, " ");
				this.page.menu
					.find(".menu-item-label")
					.filter((_, item) => item.textContent === `${group} > ${title}`)
					.parent()
					.not(":has(.menu-item-icon)")
					.prepend(`<span class="menu-item-icon">${glyph}</span>`);
				const menu = this.page.get_inner_group_button(group);
				menu.children(".dropdown-menu").addClass("dropdown-menu-right");
				menu.children("button")
					.addClass("icon-btn dx-dashboard-menu")
					.attr({ title: group, "aria-label": group })
					.html(frappe.utils.icon("es-line-dashboard", "sm"));
			};
			const current = (this.dashboard_token = Symbol());
			if (this.is_read_only && this.has_create_access) {
				add("New Dashboard", "es-line-add", async () => {
					await bundle();
					api.create(page, this.has_access);
				});
			}
			if (!enabled) {
				if (this.is_read_only && page?.is_editable) {
					add("Enable Dashboard", "es-line-zap", async () => {
						await api.call("set_enabled", { workspace: page.name, enabled: 1 });
						location.reload();
					});
				}
				return prepare.call(this);
			}
			// Initialise an empty native editor for sidebar actions. Mount its blocks only on Edit.
			const saved = this.content;
			this.content = [];
			if (!this.editor) prepare.call(this);
			else
				this.editor.isReady.then(() => {
					if (this.dashboard_token === current && this.is_read_only) this.editor.clear();
				});
			this.content = saved;
			editor.hide();
			this.body
				.find(".btn-edit-workspace")
				.off(".dinext")
				.one("click.dinext", () => {
					if (this.dashboard_token !== current) return;
					this.dashboard_token = null;
					this.dashboard?.destroy();
					editor.show();
					prepare.call(this);
				});
			// Workspace removes its own skeleton as soon as prepare_editorjs returns.
			// Keep that same Desk template visible until the layout is ready.
			const host = $('<div class="desk-page page-main-content dinext-dashboard"></div>')
				.attr("aria-busy", "true")
				.insertAfter(editor);
			this.dashboard = { destroy: () => host.remove() };
			queueMicrotask(() => {
				if (this.dashboard_token === current)
					host.html(frappe.render_template("workspace_loading_skeleton"));
			});
			bundle()
				.then(() => {
					if (this.dashboard_token !== current) return;
					this.dashboard = new api.Dashboard(this, host[0], add);
				})
				.catch(() => {
					if (this.dashboard_token === current) {
						host.remove();
						editor.show();
						footer.prop("hidden", false);
						prepare.call(this);
						frappe.msgprint(__("Unable to load the dashboard."));
					}
				});
		};
	}
	connect();
	$(document).on("app_ready", connect);
})();
