{
	const today = moment().tz(frappe.boot.dinext_attendance_zone || frappe.boot.time_zone.system).format("YYYY-MM-DD");
	frappe.query_reports["Workspace Popularity"] = {
		filters: [
			{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1,
				default: frappe.datetime.add_days(today, -6) },
			{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1,
				default: today },
		],
	};
}
