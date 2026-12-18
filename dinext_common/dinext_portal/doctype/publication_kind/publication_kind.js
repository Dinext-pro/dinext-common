frappe.ui.form.on("Publication Kind", {
	refresh(frm) {
		if (!frm.is_new()) frm.page.set_title(__(frm.doc.kind_name, null, "Publication Kind"));
	},
});
