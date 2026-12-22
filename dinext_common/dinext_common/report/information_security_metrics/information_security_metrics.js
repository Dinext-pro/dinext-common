frappe.query_reports["Information Security Metrics"] = {
	filters: [
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1,
			default: frappe.datetime.add_days(frappe.datetime.get_today(), -6) },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1,
			default: frappe.datetime.get_today() },
		{ fieldname: "resource", label: __("Privacy Resource"), fieldtype: "Link", options: "Privacy Resource" },
	],
	onload(report) {
		if (!frappe.user.has_role("Information Security Audit Exporter")) return;
		report.page.add_inner_button(__("Download Metrics as Excel"), () => {
			const filters = report.get_filter_values();
			if (filters.from_date && filters.to_date) {
				open_url_post("/api/method/dinext_common.infosec.privacy_metrics.download_security_metrics", {
					filters: JSON.stringify(filters),
				});
			}
		});
	},
};
