const personal_data_source_controller =
	"dinext_common.dinext_common.doctype.personal_data_source.personal_data_source";

async function load_personal_data_fields(frm) {
	if (!frm.doc.source_doctype) return;
	const { source_doctype, intermediate_doctype, relation_type } = frm.doc;
	const { message } = await frappe.call({
		method: personal_data_source_controller + ".field_choices",
		args: { source_doctype, intermediate_doctype },
	});
	if (source_doctype !== frm.doc.source_doctype || intermediate_doctype !== frm.doc.intermediate_doctype ||
		relation_type !== frm.doc.relation_type) return;
	frm.set_df_property("link_field", "options", relation_type === "Intermediate link" ? message.through : message.direct);
	frm.set_df_property("user_link_field", "options", message.users);
	frm.fields_dict.allowed_fields.grid.update_docfield_property("source_field", "options", message.fields);
}

frappe.ui.form.on("Personal Data Source", {
	async refresh(frm) {
		await load_personal_data_fields(frm);
		if (frm.is_new() || !frm.doc.enabled) return;
		const { message } = await frappe.call({
			method: personal_data_source_controller + ".check_configuration", args: { name: frm.doc.name },
		});
		if (!message) frm.dashboard.set_headline_alert(
			__("Review the DocType, user links and allowed fields in Personal Data Source."), "red"
		);
	},
	source_doctype: load_personal_data_fields,
	intermediate_doctype: load_personal_data_fields,
	async relation_type(frm) {
		await frm.set_value({ link_field: null, intermediate_doctype: null, user_link_field: null });
		await load_personal_data_fields(frm);
	},
});
