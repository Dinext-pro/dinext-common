{% include "dinext_common/public/js/infosec_audit_controls.js" %}

frappe.pages["audit-export"].on_page_load = (wrapper) => {
	const ui = dinext_common.infosec_ui;
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Audit Export"), single_column: true });
	const stream = page.add_field(ui.streamField([]));
	const controls = ui.filters().map((field) => page.add_field(field));
	const status = $("<p class='text-muted mt-4' role='status'></p>").appendTo(page.main);
	let nextCursor;
	let exportedFilters;

	function currentFilters() {
		return Object.fromEntries(controls.map((field) => [field.df.fieldname, field.get_value()]).filter(([, value]) => value));
	}

	async function download(cursor) {
		const selectedStream = stream.get_value();
		const filters = currentFilters();
		if (!selectedStream) return;
		page.btn_primary.prop("disabled", true);
		page.btn_secondary.prop("disabled", true);
		status.empty();
		try {
			const response = await ui.management("export_audit_events", { stream: selectedStream, filters, cursor });
			if (!response.rows.length) {
				status.text(__("No audit events match these filters."));
				page.clear_secondary_action();
				return;
			}
			const file = new Blob([JSON.stringify(response.rows, null, 2)], { type: "application/json" });
			const url = URL.createObjectURL(file);
			const link = Object.assign(document.createElement("a"), {
				href: url,
				download: `${selectedStream}-audit-${response.rows[0].event_id}.json`,
			});
			link.click();
			setTimeout(() => URL.revokeObjectURL(url), 1000);
			status.text(__("Audit events downloaded: {0}", [response.rows.length]));

			nextCursor = response.next_cursor;
			exportedFilters = JSON.stringify([selectedStream, filters]);
			if (nextCursor) {
				page.set_secondary_action(__("Download Next Page"), () => {
					if (exportedFilters === JSON.stringify([stream.get_value(), currentFilters()])) {
						return download(nextCursor);
					}
					return download();
				});
			} else {
				page.clear_secondary_action();
			}
		} finally {
			page.btn_primary.prop("disabled", false);
			page.btn_secondary.prop("disabled", false);
		}
	}

	wrapper.refresh_audit_export = async () => {
		status.empty();
		page.clear_primary_action();
		page.clear_secondary_action();
		const allowed = await frappe.xcall("dinext_common.infosec.workspace.get_export_streams");
		stream.df.options = ui.streamField(allowed).options;
		stream.set_input(allowed.includes(stream.get_value()) ? stream.get_value() : allowed[0] || "");
		if (allowed.length) page.set_primary_action(__("Download JSON"), () => download(), "download");
	};
};

frappe.pages["audit-export"].on_page_show = (wrapper) => wrapper.refresh_audit_export();
