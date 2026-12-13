frappe.ui.form.on("Portal Search Settings", {
	rebuild() {
		frappe.call({
			method: "dinext_common.portal.search_settings.rebuild_index",
			callback: () => frappe.show_alert(__("Portal search index queued")),
		});
	},
});
