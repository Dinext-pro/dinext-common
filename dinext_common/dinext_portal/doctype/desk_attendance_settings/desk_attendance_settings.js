frappe.ui.form.on("Desk Attendance Settings", {
	setup(frm) {
		frm.set_query("workspaces", () => ({ filters: { public: 1, is_hidden: 0 } }));
	},
	async refresh(frm) {
		const { timezones } = await frappe.xcall("frappe.core.doctype.system_settings.system_settings.load");
		frm.set_df_property("time_zone", "options", timezones);
		if (!frm.doc.time_zone) frm.set_value("time_zone", frappe.boot.sysdefaults.time_zone);
	},
});
