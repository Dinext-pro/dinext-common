frappe.ui.form.on("Portal Employee Event Settings", {
	setup(frm) {
		frm.set_query("birthday_policy", () => ({
			filters: { active_version: ["is", "set"] },
		}));
	},
	refresh(frm) {
		const policy = "Privacy Consent Policy";
		const canSelect = frappe.model.can_read(policy) || frappe.model.can_select(policy);
		frm.toggle_enable("birthday_policy", canSelect);
		if (!canSelect) {
			frm.set_df_property("birthday_enabled", "description",
				__("Selecting a new birthday policy requires access to published consent policies."));
		}
	},
});
