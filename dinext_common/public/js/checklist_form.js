/* global frappe, $, __ */
(() => {
	"use strict";

	const api = "dinext_common.checklists.api.";
	const tabField = "dinext_checklist_tab";
	const statusField = "dinext_checklist_status";
	const editorField = "dinext_checklist_editor";
	const listField = "dinext_checklists";
	const itemField = "dinext_checklist_items";
	const formStates = new WeakMap();
	let editorAssets;

	function loadEditor() {
		if (!editorAssets) {
			const version = frappe.boot.developer_mode || window.dev_server ? Date.now() : window._version_number;
			const load = async path => {
				const url = new URL(path, window.location.origin);
				if (version) url.searchParams.set("v", version);
				const response = await fetch(url);
				if (!response.ok) throw new Error(__("Checklists could not be loaded."));
				return response.text();
			};
			editorAssets = Promise.all([
				window.dinext?.checklists ? null : load("/assets/dinext_common/js/checklists.js"),
				load("/assets/dinext_common/css/checklists.css"),
			]).then(([script, css]) => {
				if (!window.dinext?.checklists) frappe.dom.eval(script);
				if (!window.dinext?.checklists) throw new Error(__("Checklists could not be loaded."));
				frappe.dom.set_style(css, "dinext-checklist-editor-style");
				return window.dinext.checklists;
			}).catch(error => {
				editorAssets = null;
				throw error;
			});
		}
		return editorAssets;
	}

	function syncRows(frm, field, rows, identity) {
		const childType = frappe.meta.get_docfield(frm.doctype, field).options;
		const childFields = frappe.meta.get_docfields(childType);
		const prior = new Map((frm.doc[field] || []).map(row => [row[identity], row]));
		frm.doc[field] = rows.map((values, i) => {
			const child = (values[identity] && prior.get(values[identity])) ||
				frappe.model.add_child(frm.doc, childType, field);
			for (const { fieldname } of childFields) {
				if (Object.hasOwn(values, fieldname)) child[fieldname] = values[fieldname];
			}
			child.idx = i + 1;
			values.name = child.name;
			return child;
		});
	}

	function checklistTab(frm) {
		return frm.layout.tabs.find(candidate => candidate.df.fieldname === tabField);
	}

	function ensureTab(frm) {
		const layout = frm.layout;
		let tab = checklistTab(frm);
		if (tab && frm.fields_dict[editorField]?.tab === tab && frm.fields_dict[statusField]?.tab === tab) {
			return tab;
		}

		const previous = { current_tab: layout.current_tab, section: layout.section, column: layout.column };
		if (!layout.tabs.length) {
			// A flat DocType Layout has no tab container until it needs a checklist.
			const sections = layout.page.children(".form-section, .form-dashboard-section");
			layout.setup_tabbed_layout();
			const details = layout.make_tab({ fieldname: "__details", fieldtype: "Tab Break", label: "Details" });
			details.wrapper.append(sections);
			for (const control of layout.fields_list) {
				if (control.$wrapper?.[0] && details.wrapper[0].contains(control.$wrapper[0])) {
					details.add_field(control);
				}
			}
			details.set_active();
		}
		const field = (fieldname, fieldtype, label, defaults) => ({
			fieldname, fieldtype, label, ...defaults,
			...frappe.meta.get_docfield(frm.doctype, fieldname, frm.docname),
		});
		if (!tab) {
			const df = field(tabField, "Tab Break", "Checklists", { hidden: 1 });
			layout.fields.push(df);
			tab = layout.make_tab(df);
		} else {
			layout.current_tab = tab;
			layout.make_section({ fieldtype: "Section Break" });
		}
		for (const df of [
			field(statusField, "Data", "Checklist Status", { read_only: 1 }),
			field(editorField, "HTML", "Checklists"),
		]) {
			const control = frm.fields_dict[df.fieldname];
			if (!control) {
				layout.make_field(df, undefined, true);
			} else if (control.tab !== tab) {
				if (!layout.column) layout.make_column();
				control.$wrapper.appendTo(layout.column.form);
				layout.section.add_field(control);
				layout.column.add_field(control);
				tab.add_field(control);
			}
		}
		Object.assign(layout, previous);
		return tab;
	}

	function showTab(frm, lists, status, activate = false) {
		const show = Boolean(lists.length);
		const tab = show ? ensureTab(frm) : checklistTab(frm);
		if (!tab) return;
		const wasActive = tab.is_active();
		if (show) {
			const control = frm.fields_dict[statusField];
			control.refresh();
			control.set_input(__(status || "Not Started", null, "Checklist"));
		}
		if (Boolean(tab.df.hidden) === show || tab.hidden === show) {
			tab.df = { ...tab.df, hidden: Number(!show) };
			frm.layout.refresh_tabs();
		}
		if (show && activate) tab.set_active();
		if (!show && wasActive) frm.layout.tabs.find(candidate => !candidate.hidden)?.set_active();
	}

	function isCurrent(frm, state) {
		return window.cur_frm === frm && formStates.get(frm) === state &&
			frm.doc === state.doc && frm.docname === state.target.name;
	}

	function dataFor(frm, state) {
		if (state.draft && frm.is_dirty()) {
			return { ...state.detail, lists: frm.doc[listField] || [], items: frm.doc[itemField] || [] };
		}
		return state.detail;
	}

	function updatePreview(frm, state, client, data) {
		if (!isCurrent(frm, state) || !state.detail?.summary.can_edit) return;
		const hadLists = frm.doc[listField]?.length;
		syncRows(frm, listField, data.lists, "checklist_key");
		syncRows(frm, itemField, data.items, "name");
		frm.doc[statusField] = data.lists.length ? client.progress(data.items).status : null;
		state.draft = true;
		frm.dirty();
		showTab(frm, data.lists, frm.doc[statusField], !hadLists);
	}

	async function renderEditor(frm, state) {
		const render = Symbol();
		state.render = render;
		let parent;
		try {
			const data = dataFor(frm, state);
			showTab(frm, data.lists, state.draft && frm.is_dirty() ? frm.doc[statusField] : data.summary.status);
			if (!data.lists.length) return;
			parent = frm.fields_dict[editorField].$wrapper;
			if (!parent.children().length) {
				$("<p>", { role: "status", text: __("Loading Checklists…") }).appendTo(parent);
			}
			const client = await loadEditor();
			if (!isCurrent(frm, state) || state.render !== render) return;
			const latest = dataFor(frm, state);
			if (latest.lists.length) {
				new client.Editor(parent, state.target, latest,
					changes => updatePreview(frm, state, client, changes), { showStatus: false });
			}
		} catch (error) {
			if (!isCurrent(frm, state) || state.render !== render) return;
			if (!parent) {
				frappe.show_alert({ message: __("Checklists could not be loaded."), indicator: "red" });
				return;
			}
			parent.empty();
			$("<p>", { role: "alert", text: __("Checklists could not be loaded.") }).appendTo(parent);
			const retry = __("Retry");
			$("<button>", { type: "button", class: "btn btn-default btn-xs btn-icon", "aria-label": retry, title: retry })
				.html(frappe.utils.icon("refresh", "sm"))
				.appendTo(parent).on("click", () => renderEditor(frm, state));
		}
	}

	function clearMenu(frm) {
		frm.page.menu.find("[data-dinext-checklist-menu]").closest("li").remove();
	}

	function showMenu(frm, state) {
		clearMenu(frm);
		const { summary, has_history, lists } = state.detail;
		const menuItem = (label, handler) => {
			frm.page.add_menu_item(label, async () => {
				try {
					const client = await loadEditor();
					if (isCurrent(frm, state)) await handler(client);
				} catch (error) {
					if (isCurrent(frm, state) && !error?._server_messages) {
						frappe.show_alert({ message: __("Checklists could not be loaded."), indicator: "red" });
					}
				}
			}).attr("data-dinext-checklist-menu", "1");
		};
		if (summary.can_add) {
			menuItem(__("Add Checklist"), client => client.addDialog(
				state.target, dataFor(frm, state).lists.map(list => list.title), ({ list, items }) => {
					if (!isCurrent(frm, state)) return;
					const current = dataFor(frm, state);
					updatePreview(frm, state, client, {
						lists: [...current.lists, list], items: [...current.items, ...items],
					});
					renderEditor(frm, state);
				},
			));
		}
		if (has_history || lists.length) {
			menuItem(__("Checklist History"), client => client.showHistory(state.target));
		}
	}

	async function refresh(frm) {
		if (!frappe.meta.get_docfield(frm.doctype, listField) || !frappe.meta.get_docfield(frm.doctype, itemField)) return;
		let state = formStates.get(frm);
		if (!state || !isCurrent(frm, state)) {
			const sameRecord = state?.target.name === frm.docname && !frm.is_new();
			state = { doc: frm.doc, target: { doctype: frm.doctype, name: frm.docname } };
			formStates.set(frm, state);
			clearMenu(frm);
			if (!sameRecord) {
				showTab(frm, []);
				frm.fields_dict[editorField]?.$wrapper.empty();
			}
		}
		if (frm.is_new()) return;
		const request = Symbol();
		state.request = request;
		try {
			const { message } = await frappe.call({ method: api + "detail", type: "GET", args: state.target });
			if (!isCurrent(frm, state) || state.request !== request) return;
			if (message.managed) {
				state.render = null;
				state.detail = null;
				clearMenu(frm);
				showTab(frm, []);
				return;
			}
			state.detail = message;
			showMenu(frm, state);
			renderEditor(frm, state);
		} catch (error) {
			if (!isCurrent(frm, state) || state.request !== request) return;
			clearMenu(frm);
			if (error?.exc_type === "PermissionError" || error?.status === 403) {
				state.render = null;
				state.detail = null;
				showTab(frm, []);
			} else if (!error?._server_messages) {
				frappe.show_alert({ message: __("Checklists could not be loaded."), indicator: "red" });
			}
		}
	}

	$(document).on("form-refresh.dinextChecklists", (_event, frm) => {
		refresh(frm);
	});
})();
