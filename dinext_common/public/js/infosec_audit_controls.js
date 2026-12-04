frappe.provide("dinext_common.infosec_ui");

(() => {
	const ui = dinext_common.infosec_ui;

	const outcomes = {
		pending: __("Pending"),
		success: __("Success"),
		denied: __("Denied"),
		failure: __("Failure"),
	};
	const contextLabels = {
		subject_type: __("Subject Type"),
		subject_id: __("Subject ID"),
		target_kind: __("Target Kind"),
		target_id: __("Target ID"),
		data_owner_id: __("Data Owner ID"),
		initiator_id: __("Initiator ID"),
		effective_user_id: __("Effective User ID"),
		reporter_id: __("Reporter ID"),
		auth_method: __("Authentication Method"),
		http_method: __("HTTP Method"),
		route: __("Request Route"),
		http_status: __("HTTP Status"),
		result_code: __("Result Code"),
		peer_ip: __("Peer IP Address"),
		client_ip: __("Client IP Address"),
		destination_ip: __("Destination IP Address"),
		trace_id: __("Trace ID"),
		gateway_request_id: __("Gateway Request ID"),
	};
	const exportLabels = {
		report_type: __("Report Type"),
		format: __("Export Format"),
		row_count: __("Exported Row Count"),
		selection_id: __("Selection ID"),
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
		...["subject_id", "target_id", "trace_id", "gateway_request_id"].map((fieldname) => ({
			fieldname, fieldtype: "Data", label: contextLabels[fieldname],
		})),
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

	function contextButton(eventId) {
		const button = document.createElement("button");
		button.type = "button";
		button.className = "btn btn-default btn-xs";
		button.dataset.auditContextEvent = eventId;
		button.textContent = __("Open Context");
		button.setAttribute("aria-label", __("Open Context for event {0}", [eventId]));
		return button.outerHTML;
	}

	function appendDetails(list, labels, values) {
		for (const [field, label] of Object.entries(labels)) {
			const value = values[field];
			if (value == null || value === "") continue;
			const term = document.createElement("dt");
			term.className = "col-sm-5";
			term.textContent = label;
			const detail = document.createElement("dd");
			detail.className = "col-sm-7 text-break";
			detail.textContent = String(value);
			list.append(term, detail);
		}
	}

	function showContext(button, eventId, context) {
		const list = document.createElement("dl");
		list.className = "row mb-0";
		appendDetails(list, { event_id: __("Event ID"), ...contextLabels }, { ...context, event_id: eventId });
		appendDetails(list, exportLabels, context.export ?? {});

		const title = __("Investigation Context");
		const dialog = new frappe.ui.Dialog({ title });
		dialog.$wrapper.attr({ "aria-label": title, "data-audit-investigation-context": "" });
		dialog.$body.append(list);
		const close = dialog.get_close_btn().attr("aria-label", __("Close"));
		dialog.$wrapper.one("shown.bs.modal", () => close.trigger("focus"));
		dialog.$wrapper.one("hidden.bs.modal", () => {
			dialog.$wrapper.remove();
			button.focus();
		});
		dialog.show();
	}

	ui.journal = (reportName, stream) => ({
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
			const contextAction = "[data-audit-context-event]";
			if (!wrapper.data("infosecContextKeyboard")) {
				// DataTable reserves Enter and Tab for cell editing and navigation.
				wrapper[0].addEventListener("keydown", (event) => {
					const activate = event.key === "Enter" || event.key === " ";
					if ((!activate && event.key !== "Tab") || !event.target.matches(contextAction)) return;
					event.stopPropagation();
					if (!activate) return;
					event.preventDefault();
					if (!event.repeat) event.target.click();
				}, true);
				wrapper.data("infosecContextKeyboard", true);
			}
			wrapper.off("click.infosecJournalContext", contextAction)
				.on("click.infosecJournalContext", contextAction, async (event) => {
					event.stopPropagation();
					const button = event.currentTarget;
					const eventId = button.dataset.auditContextEvent;
					button.disabled = true;
					let result;
					try {
						result = await ui.management("read_audit_events", { stream, filters: { event_id: eventId } });
					} catch {
						// Desk displays RPC errors, including a revoked journal grant.
						return;
					} finally {
						button.disabled = false;
					}
					const [view, name] = frappe.get_route();
					if (!button.isConnected || view !== "query-report" || name !== reportName) return;
					const context = result.rows[0]?.context;
					if (context) {
						showContext(button, eventId, context);
					} else {
						frappe.msgprint(__("Investigation context is unavailable for this event."));
					}
				});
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
			if (column.fieldname === "has_investigation_context" && data) {
				return value && data.event_id ? contextButton(data.event_id) : "";
			}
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
