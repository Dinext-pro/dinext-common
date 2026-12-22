/* global frappe, $, __ */
(() => {
	"use strict";

	const tab = "dinext_checklist_tab";
	const listField = "dinext_checklists";
	const itemField = "dinext_checklist_items";
	const formStates = new WeakMap();

	function loadEditor() {
		return frappe.require(["/assets/dinext_common/js/checklists.js", "/assets/dinext_common/css/checklists.css"]);
	}

	function syncRows(frm, field, rows, identity) {
		const prior = new Map((frm.doc[field] || []).map(row => [row[identity], row]));
		frm.doc[field] = rows.map((values, i) => {
			const child = (values[identity] && prior.get(values[identity])) ||
				frappe.model.add_child(frm.doc, frm.fields_dict[field].df.options, field);
			const { name, idx, done, total, status, ...businessFields } = values;
			Object.assign(child, businessFields, { idx: i + 1 });
			values.name = child.name;
			return child;
		});
	}

	function checklistTab(frm) {
		return frm.layout.tabs.find(candidate => candidate.df.fieldname === tab);
	}

	function setVisible(frm, show) {
		const field = checklistTab(frm);
		if (field) {
			field.df.hidden = Number(!show);
			frm.layout.refresh_tabs();
		}
	}

	function updatePreview(frm, Editor, state) {
		const hadLists = frm.doc[listField]?.length;
		syncRows(frm, listField, state.lists, "checklist_key");
		syncRows(frm, itemField, state.items, "name");
		const status = frm.fields_dict.dinext_checklist_status;
		frm.doc.dinext_checklist_status = state.lists.length ? Editor.progress(state.items).status : null;
		status?.refresh();
		status?.set_input(Editor.statusLabel(frm.doc.dinext_checklist_status));
		setVisible(frm, state.lists.length > 0);
		if (!hadLists && state.lists.length) checklistTab(frm)?.set_active();
		if (hadLists && !state.lists.length) frm.layout.tabs.find(candidate => !candidate.hidden)?.set_active();
		frm.dirty();
	}

	async function refresh(frm) {
		if (!checklistTab(frm) || !frm.fields_dict.dinext_checklist_editor) return;
		const target = { doctype: frm.doctype, name: frm.docname };
		const current = {};
		formStates.set(frm, current);
		setVisible(frm, false);
		if (frm.is_new()) return;

		await loadEditor();
		const controller = window.dinext.checklists;
		const state = await controller.get("detail", target);
		if (formStates.get(frm) !== current || frm.docname !== target.name || state.managed) return;
		frm.page.menu.find("[data-dinext-checklist-menu]").closest("li").remove();
		const menuItem = (label, handler) => {
			frm.page.add_menu_item(label, handler).attr("data-dinext-checklist-menu", "1");
		};
		const parent = frm.fields_dict.dinext_checklist_editor.$wrapper;
		const editor = new controller.Editor(parent, target, {
			...state,
			lists: frm.doc[listField] || state.lists,
			items: frm.doc[itemField] || state.items,
		}, data => updatePreview(frm, controller, data));
		setVisible(frm, editor.data.lists.length > 0);
		frm.fields_dict.dinext_checklist_status?.set_input(controller.statusLabel(state.summary.status));
		if (state.summary.can_add) menuItem(__("Add Checklist"), () => editor.add());
		if (state.has_history || state.lists.length) {
			menuItem(__("Checklist History"), () => controller.showHistory(target));
		}
	}

	$(document).on("form-refresh.dinextChecklists", (_event, frm) => {
		refresh(frm).catch(error => {
			if (error?.exc_type !== "PermissionError") window.dinext?.checklists?.showError(error);
		});
	});
})();
