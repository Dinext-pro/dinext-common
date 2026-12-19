frappe.ui.form.on("Corporate News Category", {
	refresh(frm) {
		if (!frm.is_new()) frm.page.set_title(__(frm.doc.category_title));
	},
});
