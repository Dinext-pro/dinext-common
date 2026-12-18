frappe.query_reports["Editorial Plan"] = {
	filters: [
		{ fieldname: "from_date", fieldtype: "Date", label: __("From Date") },
		{ fieldname: "to_date", fieldtype: "Date", label: __("To Date") },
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
			fieldname: "queue",
			fieldtype: "Select",
			label: __("Editorial Queue"),
			options: [
				{ value: "", label: "" },
				...[
					"Drafts",
					"In Review",
					"For Revision",
					"Awaiting My Decision",
					"Scheduled",
					"Expiring Soon",
					"Published",
					"Urgent",
					"Archived",
					"Needs Attention",
					"Upcoming",
				].map((value) => ({ value, label: __(value) })),
			],
		},
		{
			fieldname: "group_by",
			fieldtype: "Select",
			label: __("Group By"),
			options: [
				{ value: "", label: "" },
				...["Day", "Week", "Month", "News Category", "Publication Kind"].map((value) => ({
					value,
					label: __(value),
				})),
			],
		},
		{ fieldname: "mine", fieldtype: "Check", label: __("My Publications") },
	],
};
