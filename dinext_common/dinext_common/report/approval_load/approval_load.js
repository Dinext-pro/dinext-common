frappe.query_reports["Approval Load"] = {
	formatter(...args) { return frappe.dinext.approvalReportFormatter(...args); },
	filters: [
		{ fieldname: "include_optional_transitions", fieldtype: "Check", label: __("Optional Transitions"), default: 0 },
		{
			fieldname: "workflow",
			label: __("Workflow"),
			fieldtype: "Data",
		},
		{
			fieldname: "reference_doctype",
			label: __("Document Type"),
			fieldtype: "Data",
		},
		{
			fieldname: "chart",
			label: __("Chart"),
			fieldtype: "Select",
			options: "Open count\nOpen age",
			default: "Open count",
		},
	],
};
