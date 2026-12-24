/* global frappe, __, $ */
(() => {
	"use strict";

	const api = "dinext_common.checklists.api.";
	const itemType = "Document Checklist Item";
	const layoutFields = new Set(["Section Break", "Column Break"]);
	const loadItemMeta = () => frappe.model.with_doctype(itemType);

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
		const response = error?.responseJSON || error;
		if (!response?._server_messages) {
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

	function buttonIcon(button, label, icon) {
		button.addClass("btn-icon dinext-checklist-icon").attr({ "aria-label": label, title: label })
			.html(frappe.utils.icon(icon, "sm")).find("svg").attr("aria-hidden", "true");
		return button;
	}

	function iconAction(parent, label, icon, handler) {
		const button = $("<button>", { type: "button", class: "btn btn-default btn-xs" });
		return buttonIcon(button, label, icon).appendTo(parent).on("click", handler);
	}

	function useGridIcons(wrapper) {
		for (const [selector, icon, label] of [
			[".grid-add-row, .grid-add-multiple-rows", "add"],
			[".grid-remove-rows, .grid-remove-all-rows", "delete"],
			[".grid-download", "down-arrow"], [".grid-upload", "upload"],
			[".grid-collapse-row", "down", __("Close")], [".grid-delete-row", "delete", __("Delete")],
		]) {
			wrapper.find(selector).not(".dinext-checklist-icon").each((_index, element) => {
				const button = $(element);
				buttonIcon(button, label || button.text().trim(), icon);
			});
		}
	}

	function safeGridFields(fields, readOnly, onChange) {
		return fields.map(field => {
			const result = { ...field, read_only: readOnly ? 1 : field.read_only };
			if (!result.read_only && !layoutFields.has(field.fieldtype)) result.onchange = onChange;
			if (["Data", "Small Text", "Text", "Long Text"].includes(result.fieldtype)) {
				result.formatter = value => frappe.utils.escape_html(String(value ?? ""));
			}
			return result;
		});
	}

	const missingLink = Symbol("missing Link target");

	function trackField(field) {
		const state = { field };
		const isLink = ["Link", "Dynamic Link"].includes(field.df.fieldtype);
		field.$wrapper.on("input.dinextChecklist", () => {
			state.inputChanged = true;
			if (isLink && state.pending) state.newInput = field.get_label_value();
		});
		if (isLink) {
			const validate = field.validate.bind(field);
			field.validate = async value => {
				const valid = await validate(value);
				// Native Link validation returns no name for an absent target.
				// Keep the input and the previously accepted value on this row.
				if (value && valid == null) throw missingLink;
				return valid;
			};
		}
		const change = field.validate_and_set_in_model.bind(field);
		field.validate_and_set_in_model = (value, ...args) => {
			if (field.inside_change_event) return state.pending || Promise.resolve();
			state.attempted = value;
			state.failure = null;
			if (value == null || value === "") field.df.invalid = false;
			const pending = (async () => {
				try {
					await change(value, ...args);
				} catch (error) {
					field.inside_change_event = false;
					state.failure = { error, value };
				}
				if (state.newInput !== undefined) {
					field.set_input_value(state.newInput);
					delete state.newInput;
				}
				field.$input?.attr("aria-invalid", Boolean(state.failure || field.df.invalid));
			})();
			state.pending = pending;
			void pending.then(() => {
				if (state.pending === pending) state.pending = null;
			});
			return pending;
		};
		return state;
	}

	function sameValue(left, right) {
		return (left ?? "") === (right ?? "");
	}

	async function flushField(state) {
		const { field, pending, attempted } = state;
		const writable = () => field.get_status() === "Write";
		// Capture the live input before a pending control can format its value.
		const input = writable() && state.inputChanged ? field.get_value() : undefined;
		await pending;
		if (input !== undefined && writable() && (!pending || !sameValue(input, attempted)) &&
			(state.failure || !sameValue(input, field.get_model_value()))) {
			await field.set_value(input);
		}
		return !writable() || !(state.failure || field.df.invalid);
	}

	function showFieldError({ field, failure }) {
		const label = __(field.df.label);
		if (failure?.error === missingLink) {
			frappe.msgprint(__("Could not find {0}", [frappe.utils.escape_html(`${label}: ${failure.value}`)]));
		} else if (failure) {
			showError(failure.error);
		} else {
			frappe.msgprint(__("Invalid value for {0}", [frappe.utils.escape_html(label)]));
		}
	}

	class ChecklistRowForm {
		constructor(row, fields, refreshRows, onClose) {
			this.row = row;
			const id = row.doc.name + "-form";
			const label = __("Edit Checklist Item");
			this.panel = $("<div>", {
				id, class: "dinext-checklist-row-form", role: "group", "aria-label": label,
			});
			const actions = $("<div>", { class: "dinext-checklist-row-actions" }).appendTo(this.panel);
			this.close = iconAction(actions, __("Close"), "up-arrow", onClose);
			iconAction(actions, __("Delete"), "delete", () => this.row.remove());
			this.panel.on("keydown", event => {
				if (event.key === "Escape" && event.target.getAttribute("aria-expanded") !== "true") {
					event.stopPropagation();
					event.preventDefault();
					onClose();
				}
			});
			this.attach(row);

			// A document identity would let Layout replace the projected definitions
			// with unfiltered metadata and bind the controls to a document in locals.
			const values = fields.filter(field => !layoutFields.has(field.fieldtype));
			const editable = new Set(values.filter(field => !field.read_only).map(field => field.fieldname));
			const draft = Object.fromEntries(values.map(({ fieldname }) => [fieldname, row.doc[fieldname]]));
			this.group = new frappe.ui.FieldGroup({
				parent: this.panel, doc: draft, is_dialog: true, no_submit_on_enter: true,
				fields: fields.map(field => {
					const definition = { ...field, default: undefined };
					if (field.read_only) delete definition.read_only_depends_on;
					if (editable.has(field.fieldname)) {
						definition.onchange = () => {
							if (this.disposed) return;
							const { fieldname } = definition;
							this.row.doc[fieldname] = draft[fieldname] ?? null;
							this.row.refresh_field(fieldname);
							this.group.refresh_dependency();
							refreshRows();
						};
					}
					return definition;
				}),
			});
			this.group.make();
			this.fields = this.group.fields_list.filter(field => editable.has(field.df.fieldname)).map(trackField);
			const first = this.fields.find(({ field }) => field.get_status() === "Write" && field.$input?.length);
			if (first) first.field.set_focus();
			else this.close.trigger("focus");
		}

		attach(row) {
			this.row = row;
			this.panel.appendTo(row.wrapper);
			row.open_form_button.attr({ "aria-expanded": "true", "aria-controls": this.panel.attr("id") });
			row.row.find(".grid-static-col").prop("inert", true);
		}

		destroy(restoreFocus) {
			this.disposed = true;
			this.panel.remove();
			for (const control of this.group.fields_list) control.datepicker?.destroy?.();
			this.row.row.find(".grid-static-col").prop("inert", false);
			const button = this.row.open_form_button.attr("aria-expanded", "false").removeAttr("aria-controls");
			if (restoreFocus) button[0]?.focus({ preventScroll: true });
		}
	}

	class Editor {
		constructor(parent, target, detail, onChange, {
			showStatus = true, showAdd = true, inlineRowForm = false,
		} = {}) {
			this.parent = $(parent);
			this.target = target;
			this.fields = detail.fields;
			this.completionVisible = this.fields.some(field => field.fieldname === "completed");
			this.savedSummary = detail.summary;
			this.canEdit = detail.summary.can_edit;
			this.canAdd = detail.summary.can_add;
			this.showStatus = showStatus;
			this.showAdd = showAdd;
			this.inlineRowForm = inlineRowForm && this.canEdit;
			this.inlineRows = new WeakSet();
			this.cellFields = new Map();
			this.data = {
				lists: detail.lists.map(row => ({ ...row })),
				items: detail.items.map(row => ({ ...row })),
			};
			this.onChange = onChange;
			this.folded = new Map();
			this.render();
		}

		update() {
			if (this.disposed) return;
			this.onChange(this.data);
			this.render();
		}

		async add() {
			if (this.inlineRowForm && !await this.finishEditing()) return;
			return addDialog(this.target, this.data.lists.map(list => list.title), ({ list, items }) => {
				this.data.lists.push(list);
				this.data.items.push(...items);
				this.update();
			}).catch(showError);
		}

		renderProgress() {
			const summary = this.itemProgress(this.data.items, this.savedSummary);
			this.progressControl.attr({
				max: summary.total || 1, value: summary.done, "data-status": summary.status,
				"aria-valuetext": countLabel(summary),
			});
			this.progressCount.text(countLabel(summary));
			this.status?.text(statusLabel(summary.status));
		}

		itemProgress(items, saved) {
			return !this.completionVisible && saved.done !== undefined ? saved : progress(items);
		}

		bindInlineRow(row, refreshRows) {
			if (this.inlineRows.has(row)) return;
			this.inlineRows.add(row);
			// Pencil, row number and Grid's automatic add action all use this row method.
			row.toggle_view = (show, callback) => {
				const open = this.rowForm?.row === row;
				const changed = (show ?? !open) ? this.openRowForm(row, refreshRows)
					: open && this.closeRowForm(true);
				void Promise.resolve(changed).then(() => callback?.());
				return row;
			};
			const label = __("Edit Checklist Item");
			row.open_form_button.attr({
				role: "button", tabindex: 0, "aria-expanded": "false", "aria-label": label,
				"data-original-title": label,
			}).on("keydown", event => {
				if (event.key !== " ") return;
				event.preventDefault();
				row.toggle_view();
			});
			const makeControl = row.make_control.bind(row);
			row.make_control = column => {
				makeControl(column);
				const field = column.field;
				if (field && !field.df.read_only && !this.cellFields.has(field)) {
					this.cellFields.set(field, trackField(field));
				}
			};
		}

		async flushFields(fields) {
			const results = await Promise.all(fields.map(flushField));
			const index = results.indexOf(false);
			if (index < 0) return true;
			if (!this.disposed) showFieldError(fields[index]);
			return false;
		}

		async openRowForm(row, refreshRows) {
			if (this.rowForm?.row === row) return;
			this.blurInput();
			if (!await this.closeRowForm()) return;
			const cellFields = this.getCellFields().filter(({ field }) => field.grid_row === row);
			if (cellFields.length && !await this.flushFields(cellFields)) return;
			if (this.disposed || this.rowForm || !this.parent[0].contains(row.wrapper[0])) return;
			if (frappe.ui.form.editable_row === row) row.toggle_editable_row(false);
			this.rowForm = new ChecklistRowForm(row, this.fields, refreshRows, () => this.closeRowForm(true));
		}

		async closeRowForm(restoreFocus = false) {
			const form = this.rowForm;
			if (!form) return true;
			if (!await this.flushFields(form.fields)) return false;
			if (this.rowForm === form) this.discardRowForm(restoreFocus);
			return !this.disposed;
		}

		discardRowForm(restoreFocus) {
			this.rowForm?.destroy(restoreFocus);
			this.rowForm = null;
		}

		getCellFields() {
			for (const field of this.cellFields.keys()) {
				if (!this.parent[0].contains(field.$wrapper[0])) this.cellFields.delete(field);
			}
			return Array.from(this.cellFields.values());
		}

		blurInput() {
			const input = document.activeElement;
			if (input && this.parent[0].contains(input)) input.blur();
		}

		async prepareSave() {
			if (!this.inlineRowForm) return true;
			// Read current values even if Save was activated without a control blur.
			const fields = [...this.getCellFields(), ...(this.rowForm?.fields || [])];
			return this.flushFields(fields);
		}

		async finishEditing() {
			if (!await this.prepareSave() || this.disposed) return false;
			this.discardRowForm();
			return true;
		}

		hasPendingChanges() {
			const fields = [...this.getCellFields(), ...(this.rowForm?.fields || [])];
			return fields.some(({ field, pending, failure, inputChanged }) => pending || failure ||
				(inputChanged && field.get_status() === "Write" &&
					!sameValue(field.get_value(), field.get_model_value())));
		}

		destroy() {
			this.disposed = true;
			this.discardRowForm();
			this.cellFields.clear();
		}

		renderItems(section, list, count) {
			const items = () => this.data.items.filter(item => item.checklist_key === list.checklist_key);
			const identities = new WeakMap();
			// Standalone Grid row names must be distinct from the saved child rows.
			// Frappe uses them to cache per-row field metadata.
			const gridId = frappe.model.get_new_name(itemType);
			const data = items().map((item, index) => {
				const row = { ...item, doctype: itemType, idx: index + 1, name: `${gridId}-${index}` };
				identities.set(row, item);
				return row;
			});
			const editableFields = this.fields.filter(field => !field.read_only && !layoutFields.has(field.fieldtype));
			let grid;

			const refreshRows = () => {
				if (!grid || this.disposed) return;
				const form = this.rowForm;
				if (form?.row.grid === grid && !grid.get_data().includes(form.row.doc)) this.discardRowForm();
				for (const row of grid.grid_rows) {
					if (!row) continue;
					row.wrapper.toggleClass("dinext-checklist-completed", Boolean(Number(row.doc.completed)));
					if (this.inlineRowForm) {
						this.bindInlineRow(row, refreshRows);
						if (this.rowForm?.row.doc === row.doc && this.rowForm.row !== row) this.rowForm.attach(row);
					}
				}
				if (!this.canEdit) {
					grid.toggle_checkboxes(false);
					return;
				}
				if (!this.parent[0].contains(grid.wrapper[0])) return;
				const current = items();
				const values = grid.get_data();
				let changed = current.length !== values.length;
				const updated = values.map((row, index) => {
					const item = identities.get(row) || { checklist_key: list.checklist_key };
					if (item !== current[index]) changed = true;
					for (const { fieldname } of editableFields) {
						if (row[fieldname] !== undefined && item[fieldname] !== row[fieldname]) {
							item[fieldname] = row[fieldname];
							changed = true;
						}
					}
					identities.set(row, item);
					return item;
				});
				if (!changed) return;
				this.data.items = this.data.items.filter(item => item.checklist_key !== list.checklist_key).concat(updated);
				count.text(countLabel(this.itemProgress(updated, list)));
				this.renderProgress();
				this.onChange(this.data);
			};

			const table = frappe.ui.form.make_control({
				parent: $("<div>").appendTo(section),
				df: {
					fieldtype: "Table", fieldname: gridId,
					label: __("Checklist Items"), options: itemType, data,
					fields: safeGridFields(this.fields, !this.canEdit, refreshRows),
					read_only: Number(!this.canEdit), cannot_delete_rows: Number(!this.canEdit),
					in_place_edit: Number(!this.canEdit),
					cannot_add_rows: Number(!this.canEdit || !editableFields.some(field => field.fieldname === "subject")),
					on_add_row(index) {
						const row = this.data[index - 1];
						row.name = frappe.model.get_new_name(itemType);
						row.doctype = itemType;
					},
				},
				render_input: true,
			});
			grid = table.grid;
			table.refresh();
			useGridIcons(grid.wrapper);
			grid.wrapper[0].addEventListener("click", event => {
				if (event.target.closest?.(".btn-open-row, .row-actions")) {
					queueMicrotask(() => useGridIcons(grid.wrapper));
				}
			}, true);
			grid.delete_all_rows = () => frappe.confirm(__("Are you sure you want to delete all rows?"), () => {
				grid.df.data = [];
				grid.refresh();
			});
			grid.wrapper.on("change.dinextChecklist", refreshRows);
			refreshRows();
		}

		async rename(list) {
			if (this.inlineRowForm && !await this.finishEditing()) return;
			actionDialog({
				title: __("Rename Checklist"), primary_action_label: __("Apply"),
				fields: [{ fieldname: "title", fieldtype: "Data", label: __("Checklist Name"), default: list.title, reqd: 1 }],
			}, values => {
				list.title = values.title;
				this.update();
			});
		}

		async remove(list) {
			if (this.inlineRowForm && !await this.finishEditing()) return;
			frappe.confirm(__("Delete this checklist and its items?"), () => {
				this.data.lists = this.data.lists.filter(row => row !== list);
				this.data.items = this.data.items.filter(row => row.checklist_key !== list.checklist_key);
				this.update();
			});
		}

		async move(index, step) {
			if (this.inlineRowForm && !await this.finishEditing()) return;
			const lists = this.data.lists;
			[lists[index], lists[index + step]] = [lists[index + step], lists[index]];
			this.update();
		}

		render() {
			this.cellFields.clear();
			const active = frappe.ui.form.editable_row;
			if (active?.wrapper?.[0] && this.parent[0].contains(active.wrapper[0])) {
				active.toggle_editable_row(false);
			}
			this.parent.empty().addClass("dinext-checklist-editor")
				.toggleClass("dinext-checklist-inline-rows", this.inlineRowForm);
			const head = $("<div>", { class: "dinext-checklist-actions dinext-checklist-summary" }).appendTo(this.parent);
			this.status = this.showStatus ? $("<span>", { class: "indicator-pill" }).appendTo(head) : null;
			this.progressControl = $("<progress>", {
				class: "dinext-checklist-progress", "aria-label": __("Checklist Progress"),
			}).appendTo(head);
			this.progressCount = $("<span>", { class: "dinext-checklist-count" }).appendTo(head);
			this.renderProgress();
			if (this.canAdd && this.showAdd) iconAction(head, __("Add Checklist"), "add", () => this.add());
			if (!this.data.lists.length) {
				$("<p>", { class: "text-muted" }).text(__("No checklists yet.")).appendTo(this.parent);
				return;
			}

			this.data.lists.forEach((list, index) => {
				const rows = this.data.items.filter(item => item.checklist_key === list.checklist_key);
				const section = $("<details>", { class: "dinext-checklist-section" })
					.prop("open", this.folded.get(list.checklist_key) ?? index === 0).appendTo(this.parent);
				section.on("toggle", () => {
					const open = section.prop("open");
					this.folded.set(list.checklist_key, open);
					if (!open && this.rowForm?.panel.closest("details")[0] === section[0]) void this.closeRowForm();
				});
				const heading = $("<summary>").text(`${list.title} · `).appendTo(section);
				const count = $("<span>").text(countLabel(this.itemProgress(rows, list))).appendTo(heading);
				const actions = $("<div>", { class: "dinext-checklist-actions" }).appendTo(section);
				if (this.canEdit) {
					iconAction(actions, __("Rename Checklist"), "edit", () => this.rename(list));
					if (index) iconAction(actions, __("Move Up"), "up-arrow", () => this.move(index, -1));
					if (index < this.data.lists.length - 1) {
						iconAction(actions, __("Move Down"), "down-arrow", () => this.move(index, 1));
					}
					iconAction(actions, __("Delete Checklist"), "delete", () => this.remove(list));
				}
				this.renderItems(section, list, count);
			});
		}
	}

	async function openEditor(target, detail, onSaved) {
		const current = detail || await get("detail", target);
		await loadItemMeta();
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
		get, save, progress, statusLabel, countLabel, loadItemMeta, Editor, openEditor, addDialog, itemDialog,
		iconAction, showHistory, showError,
	});
})();
