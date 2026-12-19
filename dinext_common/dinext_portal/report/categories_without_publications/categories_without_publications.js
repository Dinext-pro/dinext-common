frappe.query_reports["Categories Without Publications"] = {
	formatter(value, row, column, data, format) {
		if (column.fieldname === "days" && value == null) return "—";
		if (column.fieldname === "topic" && data?.topic_label) {
			frappe.utils.add_link_title("Corporate News Category", value, data.topic_label);
		}
		return format(value, row, column, data);
	},
	filters: [
		{
			fieldname: "from_date",
			fieldtype: "Date",
			label: __("From Date"),
			reqd: 1,
			default: frappe.datetime.add_days(frappe.datetime.get_today(), -29),
		},
		{
			fieldname: "to_date",
			fieldtype: "Date",
			label: __("To Date"),
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "topic",
			fieldtype: "Link",
			label: __("News Category"),
			options: "Corporate News Category",
		},
	],
};
