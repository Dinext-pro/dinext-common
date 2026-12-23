/* global frappe, __, $ */
(() => {
	"use strict";

	const api = "dinext_common.checklists.api.";
	const itemType = "Document Checklist Item";
	const layoutFields = new Set(["Section Break", "Column Break"]);

	async function get(method, args) {
		const response = await frappe.call({ method: api + method, type: "GET", args });
		return response.message;
	}

	async function save(target, expected, data) {
		const response = await frappe.call({
			method: api + "save", type: "POST",
			args: { ...target, expected_modified: expected, data },
		});
		return response.message;
	}

	function progress(items) {
		const done = items.filter(row => Number(row.completed)).length;
		const total = items.length;
		return { done, total, status: !done ? "Not Started" : done === total ? "Completed" : "In Progress" };
	}

	function statusLabel(status) {
		switch (status) {
			case "Completed": return __("Completed", null, "Checklist");
			case "In Progress": return __("In Progress", null, "Checklist");
			default: return __("Not Started", null, "Checklist");
		}
	}

	function countLabel(summary) {
		return __("{0}/{1}", [summary.done, summary.total], "Checklist");
	}

	function showError(error) {
		if (!error?._server_messages) {
			frappe.show_alert({ message: __("Checklist changes could not be saved. Try again."), indicator: "red" });
		}
	}

	function fieldsForDialog(fields, data) {
		return fields.map(field => ({
			...field,
			default: data?.[field.fieldname] ?? field.default,
		}));
	}

	// Keep the dialog and its values until the operation succeeds.
	function actionDialog(options, submit) {
		const dialog = new frappe.ui.Dialog({
			...options,
			primary_action: async values => {
				const button = dialog.get_primary_btn();
				button.prop("disabled", true);
				try {
					await submit(values);
					dialog.hide();
				} catch (error) {
					showError(error);
				} finally {
					button.prop("disabled", false);
				}
			},
		});
		dialog.show();
		return dialog;
	}

	async function addDialog(target, usedTitles, submit) {
		const templates = await get("templates", target);
		const fields = [{ fieldname: "title", fieldtype: "Data", label: __("Checklist Name"), reqd: 1 }];
		if (templates.length) {
			fields.push({
				fieldname: "template", fieldtype: "Select", label: __("Checklist Template"),
				options: ["", ...templates.map(value => ({ value, label: frappe.utils.escape_html(value) }))],
				onchange() {
					const selected = this.get_value();
					if (selected && !dialog.get_value("title")) dialog.set_value("title", selected);
				},
			});
		}
		const dialog = actionDialog({
			title: __("Add Checklist"), fields, primary_action_label: __("Add"), animate: false,
		}, async values => {
			const result = await get("prepare_list", { ...target, ...values });
			if (values.template) result.list.title = uniqueTitle(result.list.title, usedTitles);
			await submit(result);
		});
		return dialog;
	}

	function uniqueTitle(title, usedTitles) {
		const names = new Set(usedTitles.map(name => name.toLocaleLowerCase()));
		let result = title;
		for (let number = 2; names.has(result.toLocaleLowerCase()); number += 1) {
			const suffix = ` (${number})`;
			result = title.slice(0, 140 - suffix.length) + suffix;
		}
		return result;
	}

	function itemDialog(fields, row, submit) {
		const editable = fields.some(field => !field.read_only && !layoutFields.has(field.fieldtype));
		if (!editable) return;
		return actionDialog({
			title: row ? __("Edit Checklist Item") : __("Add Checklist Item"),
			fields: fieldsForDialog(fields, row), primary_action_label: __("Apply"),
		}, values => submit({ ...row, ...values }));
	}

	function action(parent, label, handler) {
		return $("<button>", { type: "button", class: "btn btn-default btn-xs" })
			.text(label).appendTo(parent).on("click", handler);
	}

	function safeGridFields(fields, readOnly) {
		return fields.map(field => {
			const result = { ...field, read_only: readOnly ? 1 : field.read_only };
			if (["Data", "Small Text", "Text", "Long Text"].includes(result.fieldtype)) {
				result.formatter = value => frappe.utils.escape_html(String(value ?? ""));
			}
			return result;
		});
	}

	class Editor {
		constructor(parent, target, detail, onChange) {
			this.parent = $(parent);
			this.target = target;
			this.fields = detail.fields;
			this.canEdit = detail.summary.can_edit;
			this.canAdd = detail.summary.can_add;
			this.previewId = frappe.model.get_new_name(itemType);
			this.data = {
				lists: detail.lists.map(row => ({ ...row })),
				items: detail.items.map(row => ({ ...row })),
			};
			this.onChange = onChange;
			this.folded = new Map();
			this.render();
		}

		update() {
			this.onChange(this.data);
			this.render();
		}

		add() {
			return addDialog(this.target, this.data.lists.map(list => list.title), ({ list, items }) => {
				this.data.lists.push(list);
				this.data.items.push(...items);
				this.update();
			}).catch(showError);
		}

		editItems(list, items) {
			const editId = frappe.model.get_new_name(itemType);
			const data = items.map((row, i) => ({
				...row, doctype: itemType, idx: i + 1, name: `${editId}-${i}`,
			}));
			// Frappe caches field properties by row name, including read-only flags.
			const names = new Map(data.map((row, i) => [row.name, items[i].name]));
			const dialog = actionDialog({
				title: __("Checklist Items"),
				size: "large",
				fields: [{
					fieldname: "rows", label: __("Checklist Items"), fieldtype: "Table",
					options: itemType, fields: safeGridFields(this.fields, false), data,
					cannot_add_rows: !this.fields.some(field => field.fieldname === "subject" && !field.read_only),
				}],
				primary_action_label: __("Apply"),
			}, values => {
				const rows = (values.rows || []).map(row => {
					const { name, idx, docstatus, __islocal, ...result } = row;
					if (names.get(name)) result.name = names.get(name);
					return { ...result, checklist_key: list.checklist_key };
				});
				const state = this.data.items.filter(row => row.checklist_key !== list.checklist_key);
				this.data.items = [...state, ...rows];
				this.update();
			});
			dialog.get_field("rows").grid.refresh();
		}

		rename(list) {
			actionDialog({
				title: __("Rename Checklist"), primary_action_label: __("Apply"),
				fields: [{ fieldname: "title", fieldtype: "Data", label: __("Checklist Name"), default: list.title, reqd: 1 }],
			}, values => {
				list.title = values.title;
				this.update();
			});
		}

		remove(list) {
			frappe.confirm(__("Delete this checklist and its items?"), () => {
				this.data.lists = this.data.lists.filter(row => row !== list);
				this.data.items = this.data.items.filter(row => row.checklist_key !== list.checklist_key);
				this.update();
			});
		}

		move(index, step) {
			const lists = this.data.lists;
			[lists[index], lists[index + step]] = [lists[index + step], lists[index]];
			this.update();
		}

		render() {
			this.parent.empty().addClass("dinext-checklist-editor");
			const head = $("<div>", { class: "dinext-checklist-actions" }).appendTo(this.parent);
			const summary = progress(this.data.items);
			$("<span>", { class: "indicator-pill" }).text(
				`${statusLabel(summary.status)} · ${countLabel(summary)}`
			).appendTo(head);
			if (this.canAdd) action(head, __("Add Checklist"), () => this.add());
			if (!this.data.lists.length) {
				$("<p>", { class: "text-muted" }).text(__("No checklists yet.")).appendTo(this.parent);
				return;
			}

			this.data.lists.forEach((list, index) => {
				const rows = this.data.items.filter(item => item.checklist_key === list.checklist_key);
				const section = $("<details>", { class: "dinext-checklist-section" })
					.prop("open", this.folded.get(list.checklist_key) ?? index === 0).appendTo(this.parent);
				section.on("toggle", () => this.folded.set(list.checklist_key, section.prop("open")));
				$("<summary>").text(`${list.title} · ${countLabel(progress(rows))}`).appendTo(section);
				const actions = $("<div>", { class: "dinext-checklist-actions" }).appendTo(section);
				if (this.canEdit) {
					action(actions, __("Edit Checklist Items"), () => this.editItems(list, rows));
					action(actions, __("Rename Checklist"), () => this.rename(list));
					if (index) action(actions, __("Move Up"), () => this.move(index, -1));
					if (index < this.data.lists.length - 1) action(actions, __("Move Down"), () => this.move(index, 1));
					action(actions, __("Delete Checklist"), () => this.remove(list));
				}

				const grid = frappe.ui.form.make_control({
					parent: $("<div>").appendTo(section),
					df: {
						fieldtype: "Table", fieldname: "checklist_items_preview", label: __("Checklist Items"),
						options: itemType, read_only: 1, cannot_add_rows: 1, cannot_delete_rows: 1,
						data: rows.map((row, i) => ({
							...row, doctype: itemType, idx: i + 1, name: `${this.previewId}-${index}-${i}`,
						})),
						fields: safeGridFields(this.fields, true),
					},
					render_input: true,
				});
				grid.refresh();
			});
		}
	}

	async function openEditor(target, detail, onSaved) {
		const current = detail || await get("detail", target);
		await frappe.model.with_doctype(itemType);
		let editor;
		const options = {
			title: __("Checklists"), size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "editor" }],
		};
		const onSubmit = async () => {
			const saved = await save(target, current.modified, editor.data);
			await onSaved?.(saved);
		};
		const dialog = current.summary.can_edit
			? actionDialog({ ...options, primary_action_label: __("Save") }, onSubmit)
			: new frappe.ui.Dialog(options);
		if (!current.summary.can_edit) dialog.show();
		editor = new Editor(dialog.get_field("editor").$wrapper, target, current, () => {});
		dialog.set_secondary_action_label(__("Checklist History"));
		dialog.set_secondary_action(() => showHistory(target));
		return dialog;
	}

	async function showHistory(target) {
		let before = null;
		const dialog = new frappe.ui.Dialog({
			title: __("Checklist History"),
			fields: [{ fieldtype: "HTML", fieldname: "history" }],
			size: "large",
		});
		const host = dialog.get_field("history").$wrapper;
		const rows = $("<ul>", { class: "list-unstyled dinext-checklist-history" }).appendTo(host);
		const more = action(host, __("Show More"), () => load().catch(showError)).hide();
		async function load() {
			more.prop("disabled", true);
			try {
				const result = await get("history", { ...target, before });
				if (!before && !result.events.length) {
					$("<p>", { class: "text-muted" }).text(__("No checklist history yet.")).appendTo(host);
				}
				for (const event of result.events) {
					const row = $("<li>").appendTo(rows);
					$("<strong>").text(event.checklist_title).appendTo(row);
					if (event.item_subject) $("<div>").text(event.item_subject).appendTo(row);
					$("<small>").text(__("{0} · {1} · {2}", [
						Number(event.completed) ? __("Item Completed") : __("Completion Removed"),
						event.actor, frappe.datetime.str_to_user(event.occurred_at),
					], "Checklist History")).appendTo(row);
				}
				before = result.next;
				more.toggle(Boolean(before));
			} finally {
				more.prop("disabled", false);
			}
		}
		dialog.show();
		load().catch(showError);
	}

	frappe.provide("dinext.checklists");
	Object.assign(window.dinext.checklists, {
		get, save, progress, statusLabel, countLabel, Editor, openEditor, addDialog, itemDialog, showHistory, showError,
	});
})();
