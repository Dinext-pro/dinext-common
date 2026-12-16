frappe.ui.form.on("Workspace", {
	refresh(frm) {
		const widgets = frm.doc.__onload?.dinext_dashboard_widget_fields || [];
		// Desk hides empty tabs and keeps any unrelated fields on customized tabs.
		for (const { df } of frm.fields) {
			const hide = widgets.includes(df.fieldname);
			if (hide && !df.hidden) {
				df.dinext_dashboard_hidden = true;
				frm.toggle_display(df.fieldname, false);
			} else if (!hide && df.dinext_dashboard_hidden) {
				delete df.dinext_dashboard_hidden;
				frm.toggle_display(df.fieldname, true);
			}
		}
		if (widgets.length && frm.get_active_tab()?.is_hidden()) {
			frm.layout.tabs.find((tab) => !tab.is_hidden())?.set_active();
		}
	},
});
