// The only bridge into Desk. Preserve the native sidebar, Workspace commands and Editor.js.
(() => {
	frappe.provide("dinext_common.dashboard");
	const api = dinext_common.dashboard;
	api.call = (name, args) => frappe.xcall("dinext_common.dinext_dashboard.api." + name, args);
	api.renderers = new Map();
	api.register = (name, renderer) => api.renderers.set(name, renderer);
	const bundle = () =>
		frappe.require(["dinext-dashboard.bundle.css", "dinext-dashboard.bundle.js"]);
	const sidebarEditors = new WeakMap();
	const sidebarSections = ".standard-sidebar-section";
	const sidebarEditEvent = "page-change.dinextDashboardSidebar";
	const menuShift = "--dx-sidebar-menu-shift";

	function positionSidebarMenu(event) {
		const button = event.target.closest(".show-control .sidebar-item-control .setting-btn");
		const menu = button?.nextElementSibling;
		if (!menu?.matches(".dropdown-list")) return;
		queueMicrotask(() => {
			if (!menu.isConnected || menu.classList.contains("hidden") || !menu.closest(".dx-editing-sidebar")) return;
			menu.style.removeProperty(menuShift);
			const rect = menu.getBoundingClientRect();
			let left = 0;
			let top = 0;
			let right = document.documentElement.clientWidth;
			let bottom = document.documentElement.clientHeight;
			for (let parent = menu.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
				const { overflowX, overflowY } = getComputedStyle(parent);
				if (overflowX === "visible" && overflowY === "visible") continue;
				const bounds = parent.getBoundingClientRect();
				if (overflowX !== "visible") {
					left = Math.max(left, bounds.left + parent.clientLeft);
					right = Math.min(right, bounds.left + parent.clientLeft + parent.clientWidth);
				}
				if (overflowY !== "visible") {
					top = Math.max(top, bounds.top + parent.clientTop);
					bottom = Math.min(bottom, bounds.top + parent.clientTop + parent.clientHeight);
				}
			}
			const above = button.getBoundingClientRect().top - rect.height;
			const preferredTop = rect.bottom > bottom && above >= top ? above : rect.top;
			const x = Math.max(left, Math.min(rect.left, right - rect.width)) - rect.left;
			const y = Math.max(top, Math.min(preferredTop, bottom - rect.height)) - rect.top;
			if (x || y) menu.style.setProperty(menuShift, `translate(${x}px, ${y}px)`);
		});
	}

	function sidebarEditor(workspace) {
		const { sidebar } = workspace;
		const route = frappe.get_route_str();
		const sortables = new Map();
		const isCurrentPage = () =>
			frappe.get_route_str() === route && workspace.wrapper.is(":visible");

		const editor = {
			show() {
				const sections = sidebar.children(sidebarSections).has(".sidebar-item-container.is-draggable");
				sidebar.toggleClass("show-hidden-workspaces dx-editing-sidebar", sections.length > 0);
				sections.addClass("show-control").each((_, section) => {
					const scope = section.dataset.title;
					$(section).find(".nested-container").addBack().each((_, container) => {
						if (sortables.has(container)) return;
						Sortable.get(container)?.destroy();
						sortables.set(container, new Sortable(container, {
							handle: ".drag-handle",
							draggable: ".sidebar-item-container.is-draggable",
							group: `dinext-dashboard-sidebar-${scope}`,
							animation: 150,
							fallbackOnBody: true,
							swapThreshold: 0.65,
							onEnd({ from, to, oldIndex, newIndex }) {
								if (from === to && oldIndex === newIndex) return;
								// Frappe saves one section per request and gives the personal section priority.
								const { sorted_public_items, sorted_private_items } = workspace;
								workspace.sorted_public_items = [];
								workspace.sorted_private_items = [];
								try {
									workspace.prepare_sorted_sidebar(scope === "Public");
									workspace.update_sorted_sidebar();
								} finally {
									workspace.sorted_public_items = sorted_public_items;
									workspace.sorted_private_items = sorted_private_items;
								}
							},
						}));
					});
				});
			},
			clear() {
				for (const sortable of sortables.values()) sortable.destroy();
				sortables.clear();
				sidebar.removeClass("show-hidden-workspaces dx-editing-sidebar");
				sidebar.children(sidebarSections).removeClass("show-control")
					.find(".sidebar-item-control > .dropdown-list").addClass("hidden")
					.each((_, menu) => menu.style.removeProperty(menuShift));
			},
		};

		const stop = () => {
			if (sidebarEditors.get(workspace) !== editor) return;
			sidebarEditors.delete(workspace);
			$(document).off(sidebarEditEvent, pageChanged);
			sidebar[0].removeEventListener("click", positionSidebarMenu, true);
			editor.clear();
		};
		const pageChanged = () => {
			if (isCurrentPage()) return;
			if (sidebar.closest(".overlay-sidebar").hasClass("opened")) workspace.page.close_sidebar?.();
			stop();
		};
		return (editing) => {
			if (!editing) return stop();
			if (sidebarEditors.has(workspace) || !isCurrentPage()) return;
			sidebarEditors.set(workspace, editor);
			$(document).on(sidebarEditEvent, pageChanged);
			sidebar[0].addEventListener("click", positionSidebarMenu, true);
			editor.show();
		};
	}

	function connect() {
		const proto = frappe.views?.Workspace?.prototype;
		if (!proto || proto.dinext_dashboard_bridge) return;
		proto.dinext_dashboard_bridge = true;
		const makeSidebar = proto.make_sidebar;
		proto.make_sidebar = function () {
			const editor = sidebarEditors.get(this);
			editor?.clear();
			const result = makeSidebar.apply(this, arguments);
			editor?.show();
			return result;
		};
		const showSidebarActions = proto.show_sidebar_actions;
		proto.show_sidebar_actions = function () {
			if (this.is_read_only && this.dashboard) {
				sidebarEditors.get(this)?.show();
				return;
			}
			return showSidebarActions.apply(this, arguments);
		};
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
			const setSidebarEditing = sidebarEditor(this);
			this.dashboard = { destroy: () => host.remove() };
			queueMicrotask(() => {
				if (this.dashboard_token === current)
					host.html(frappe.render_template("workspace_loading_skeleton"));
			});
			bundle()
				.then(() => {
					if (this.dashboard_token !== current) return;
					this.dashboard = new api.Dashboard(this, host[0], add, setSidebarEditing);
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
