frappe.ui.form.on("Dinext Organization Chart Settings", {
	refresh(frm) {
		frm.trigger("load_directory_fields");
	},

	directory_doctype(frm) {
		for (const field of ["employee_link_field", "display_name_field", "designation_field", "photo_field"]) {
			frm.set_value(field, "");
		}
		frm.trigger("load_directory_fields");
	},

	async load_directory_fields(frm) {
		const doctype = frm.doc.directory_doctype;
		if (!doctype) return;
		await frappe.model.with_doctype(doctype);
		if (doctype !== frm.doc.directory_doctype) return;

		const fields = frappe.get_meta(doctype).fields;
		const choices = {
			employee_link_field: (field) => field.fieldtype === "Link" && field.options === "Employee",
			display_name_field: (field) => ["Data", "Read Only"].includes(field.fieldtype),
			designation_field: (field) => ["Data", "Link", "Read Only"].includes(field.fieldtype),
			photo_field: (field) => ["Attach Image", "Attach"].includes(field.fieldtype),
		};
		for (const [name, allowed] of Object.entries(choices)) {
			const options = fields.filter(allowed).map(({ fieldname, label }) => ({
				label: __(label),
				value: fieldname,
			}));
			frm.set_df_property(name, "options", [{ label: "", value: "" }, ...options]);
		}
	},
});
