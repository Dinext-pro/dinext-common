frappe.ui.form.on("Fuzzy Search Settings", {
	refresh(frm) {
		frm.set_df_property("providers", "cannot_add_rows", 1);
		frm.set_df_property("providers", "cannot_delete_rows", 1);
		frm.refresh_field("providers");
		frm.add_custom_button(__("Refresh Status"), () => {
			if (frm.is_dirty()) return frappe.msgprint(__("Save your changes before refreshing."));
			return frm.reload_doc();
		});
	},
	async rebuild(frm) {
		if (frm.is_dirty()) return frappe.msgprint(__("Save your changes before rebuilding."));
		await frappe.call({ method: "dinext_common.desk_search.search_settings.rebuild_index" });
		frappe.show_alert(__("Text index rebuild queued"));
	},
});

frappe.ui.form.on("Search Language Profile", {
	language_profiles_add(frm, cdt, cdn) {
		// Desk can prefill Language from the user's defaults without a change event.
		if (locals[cdt][cdn].language) return frm.script_manager.trigger("language", cdt, cdn);
	},
	async language(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const language = row.language;
		const mode = language ? (await frappe.call({
			method: "dinext_common.desk_search.search_settings.language_mode",
			type: "GET", args: { language },
		})).message : "";
		if (locals[cdt]?.[cdn] === row && row.language === language) {
			row.search_mode = mode;
			frm.refresh_field("language_profiles");
		}
	},
});
