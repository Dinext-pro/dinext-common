frappe.ui.form.on("Global Search Settings", {
	refresh(frm) {
		if (frappe.user.has_role("System Manager")) {
			frm.add_custom_button(__("Fuzzy Search Settings"), () =>
				frappe.set_route("Form", "Fuzzy Search Settings")
			);
		}
	},
});
