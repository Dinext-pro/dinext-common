frappe.ui.form.on("Privacy Consent Version", {
	setup(frm) {
		frm.set_query("audience", () => ({query: "dinext_common.infosec.settings.search_scope_metadata"}));
	},
	refresh(frm) {
		// The policy manager can select Role links without general read access to Role.
		frm.set_df_property("audience", "ignore_link_validation", true);
	},
});
