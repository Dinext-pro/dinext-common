(() => {
	async function refresh_choices(frm) {
		const grid = frm.fields_dict.transitions?.grid;
		const document_type = frm.doc.document_type;
		if (!grid || !document_type) return;
		const request = frappe.xcall(
			"dinext_common.workflow_approval.candidates.get_approval_candidate_choices",
			{ document_type }
		);
		frm.workflow_candidate_choices = request;
		const choices = await request;
		if (frm.workflow_candidate_choices !== request || frm.doc.document_type !== document_type) return;

		grid.update_docfield_property("custom_approver_field", "options", ["", ...choices.fields]);
		grid.update_docfield_property("custom_approver_field", "ignore_validation", true);
		grid.update_docfield_property("custom_approver_provider", "options", ["", ...choices.providers]);
		grid.update_docfield_property("custom_approver_provider", "ignore_validation", true);
	}

	frappe.ui.form.on("Workflow", {
		refresh: refresh_choices,
		document_type: refresh_choices,
	});
})();
