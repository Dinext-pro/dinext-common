frappe.ui.form.on("Information Security Settings", {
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
