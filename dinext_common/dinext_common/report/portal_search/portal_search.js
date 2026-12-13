frappe.query_reports["Portal Search"] = {
	filters: [
		{fieldname: "query", label: __("Query"), fieldtype: "Data", reqd: 1},
		{fieldname: "source", label: __("Source"), fieldtype: "Link", options: "DocType"},
		{fieldname: "from_date", label: __("From Date"), fieldtype: "Date"},
		{fieldname: "to_date", label: __("To Date"), fieldtype: "Date"},
	],
	formatter(value, row, column, data, default_formatter) {
		if (column.fieldname === "title" && data?.route?.startsWith("/app/")) {
			return $("<a>").attr("href", data.route).text(value || "").prop("outerHTML");
		}
		if (["title", "summary", "source"].includes(column.fieldname)) {
			return $("<span>").text(column.fieldname === "source" ? __(value || "") : value || "").prop("outerHTML");
		}
		return default_formatter(value, row, column, data);
	},
};
