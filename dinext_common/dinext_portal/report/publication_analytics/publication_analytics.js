frappe.query_reports["Publication Analytics"] = {
	formatter(value, row, column, data, format) {
		if (["openings", "readers", "average"].includes(column.fieldname) && value == null) return "—";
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
		{
			fieldname: "publication_kind",
			fieldtype: "Link",
			label: __("Publication Kind"),
			options: "Publication Kind",
		},
		{ fieldname: "publication", fieldtype: "Link", label: __("Publication"), options: "Corporate News" },
		{ fieldname: "company", fieldtype: "Link", label: __("Company"), options: "Company" },
		{ fieldname: "author", fieldtype: "Link", label: __("Author"), options: "User" },
		{
			fieldname: "rank_by",
			fieldtype: "Select",
			label: __("Rank By"),
			options: [
				{ value: "", label: "" },
				...["Openings", "Unique Readers", "Comments", "Ratings", "Average Rating (1-5)"].map(
					(value) => ({ value, label: __(value) })
				),
			],
		},
	],
};
