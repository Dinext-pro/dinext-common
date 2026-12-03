frappe.provide("dinext_common.infosec_ui");

(() => {
	const ui = dinext_common.infosec_ui;

	const outcomes = {
		pending: __("Pending"),
		success: __("Success"),
		denied: __("Denied"),
		failure: __("Failure"),
	};

	ui.filters = () => [
		{ fieldname: "from_date", fieldtype: "Date", label: __("From Date") },
		{ fieldname: "to_date", fieldtype: "Date", label: __("To Date") },
		{ fieldname: "kind", fieldtype: "Data", label: __("Event Type") },
		{
			fieldname: "outcome",
			fieldtype: "Select",
			label: __("Outcome"),
			options: ["", ...Object.entries(outcomes).map(([value, label]) => ({ label, value }))],
		},
		{ fieldname: "actor", fieldtype: "Data", label: __("Actor") },
		{ fieldname: "target_type", fieldtype: "Data", label: __("Target Type") },
		{ fieldname: "target_name", fieldtype: "Data", label: __("Target Name") },
		{ fieldname: "session_id", fieldtype: "Data", label: __("Session ID") },
		{ fieldname: "request_id", fieldtype: "Data", label: __("Request ID") },
		{ fieldname: "event_id", fieldtype: "Data", label: __("Event ID") },
		{ fieldname: "source", fieldtype: "Data", label: __("Source") },
		{ fieldname: "generation", fieldtype: "Data", label: __("Generation") },
	];

	ui.streamField = (allowed = ["application", "administrative"]) => ({
		fieldname: "stream",
		fieldtype: "Select",
		label: __("Audit Journal"),
		options: [
			{ label: __("Application Audit Journal"), value: "application" },
			{ label: __("Administrative Audit Journal"), value: "administrative" },
		].filter(({ value }) => allowed.includes(value)),
		default: allowed[0],
		reqd: 1,
	});

	ui.management = (method, args) =>
		frappe.xcall(`dinext_common.infosec.management.${method}`, args);

	function cellLink(url, value, journalFilter = false) {
		const anchor = document.createElement("a");
		anchor.href = url;
		anchor.textContent = value;
		if (journalFilter) anchor.setAttribute("data-audit-journal-filter", "");
		return anchor.outerHTML;
	}

	ui.journal = (reportName) => ({
		filters: [
			...ui.filters().map((field) => ({
				...field,
				on_change(report) {
					if (report._no_refresh) return;
					report.get_filter("cursor").value = "";
					report.refresh(true);
				},
			})),
			{ fieldname: "cursor", fieldtype: "Data", hidden: 1 },
		],
		onload(report) {
			const unavailable = new Set([__("Print"), __("PDF"), __("Export"), __("Setup Auto Email"), __("Add Column")]);
			report.menu_items = report.menu_items.filter((item) => !unavailable.has(item.label));
			report.page.clear_menu();
			report.set_menu_items();
			const routeName = report.report_name;
			const wrapper = $(report.page.wrapper);
			// Desk's route handler ignores a same-path navigation with only new parameters.
			wrapper.off("click.infosecJournal", "[data-audit-journal-filter]")
				.on("click.infosecJournal", "[data-audit-journal-filter]", (event) => event.stopPropagation());
			wrapper.off("show.infosecJournal").on("show.infosecJournal", () => {
				const [view, name] = frappe.get_route();
				if (view === "query-report" && name === routeName && report.report_name === name && !frappe.has_route_options()) {
					report.toggle_report(false);
					report.refresh();
				}
			});
		},
		formatter(value, row, column, data, defaultFormatter) {
			if (!data || !value) return defaultFormatter(value, row, column, data);
			const field = column.fieldname;
			if (field === "target_name" && data.target_route) return cellLink(data.target_route, value);
			if (["session_id", "request_id"].includes(field)) {
				const params = new URLSearchParams({ [field]: value });
				return cellLink(`/app/query-report/${encodeURIComponent(reportName)}?${params}`, value, true);
			}
			if (field === "outcome" && Object.hasOwn(outcomes, value)) {
				return frappe.utils.escape_html(outcomes[value]);
			}
			if (field === "snapshot_id") {
				return cellLink(`/app/audit-snapshots?${new URLSearchParams({ snapshot_id: value })}`, value);
			}
			return frappe.utils.escape_html(String(value));
		},
	});
})();
