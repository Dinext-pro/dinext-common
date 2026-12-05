frappe.ui.form.on("Privacy Consent Policy", {
	refresh(frm) {
		if (!frm.is_new()) frm.disable_save();
	},
});
