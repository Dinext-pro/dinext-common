frappe.ui.form.on("Information Security Settings", {
	setup(frm) {
		const query = "dinext_common.infosec.settings.search_scope_metadata";
		frm.set_query("application", "scope", () => "frappe.core.doctype.module_def.module_def.get_installed_apps");
		frm.set_query("role", "scope", () => query);
		frm.set_query("target_type", "scope", (_doc, cdt, cdn) => {
			const { target_kind, application, role } = locals[cdt][cdn];
			return { query, params: { doctype: target_kind, as_autocomplete: true, filters: { application, role } } };
		});
	},
	onload_post_render(frm) {
		const grid = frm.fields_dict.scope.grid;
		// The settings controller validates target names and Frappe validates Role links on save.
		grid.update_docfield_property("target_type", "ignore_validation", true);
		grid.update_docfield_property("role", "ignore_link_validation", true);
		grid.update_docfield_property("role", "only_select", true);
	},
	async refresh(frm) {
		if (!frm.doc.integrity_adapter) return;

		const verification = await frappe.xcall("dinext_common.infosec.management.get_integrity_status");
		if (cur_frm !== frm || !verification) return;

		if (verification.status === "pending") {
			frm.set_intro(__("Waiting for the first integrity check."), "blue");
			return;
		}
		const checkedAt = new Date(verification.checked_at).toLocaleString(frappe.boot.lang || undefined);
		if (verification.status === "failure") {
			frm.set_intro(__("The integrity check failed on {0}.", [checkedAt]), "red");
		} else if (verification.status === "success") {
			frm.set_intro(__("The integrity check succeeded on {0}.", [checkedAt]), "green");
		}
	},
});

frappe.ui.form.on("Information Security Scope", {
	target_kind(_frm, cdt, cdn) {
		return frappe.model.set_value(cdt, cdn, { target_type: null, target_name: null });
	},
});
