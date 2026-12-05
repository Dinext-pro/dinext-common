{% include "dinext_common/public/js/infosec_audit_controls.js" %}

frappe.pages["audit-rotation"].on_page_load = (wrapper) => {
	const ui = dinext_common.infosec_ui;
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Audit Rotation"), single_column: true });
	const status = $("<dl class='mt-4' role='status'></dl>").appendTo(page.main);
	let latestRequest = 0;
	const stateLabels = {
		open: __("Open"),
		sealed: __("Sealed"),
		archive_count_mismatch: __("Archive Event Count Mismatch"),
		archive_corrupt_record: __("Invalid Records in Sealed Generation"),
		archive_unavailable: __("Archive Unavailable"),
		archive_unconfirmed: __("Archive Confirmation Pending"),
		archive_unconfigured: __("Archive Adapter Missing"),
	};

	function render(values) {
		status.empty();
		for (const [label, value] of [
			[__("Generation"), values.generation],
			[__("Status"), stateLabels[values.status] || values.status],
			[__("Event Count"), values.event_count],
			[__("Archived Generation"), values.archived_generation],
			[__("Archive Receipt"), values.receipt],
			[__("Archive Digest"), values.digest],
		]) {
			if (value == null || value === "") continue;
			$("<dt>").text(label).appendTo(status);
			$("<dd>").text(String(value)).appendTo(status);
		}
	}

	function refresh() {
		const request = ++latestRequest;
		status.empty();
		return ui.management("get_rotation_status", { stream: stream.get_value() }).then((values) => {
			if (latestRequest === request) render(values);
		});
	}

	const stream = page.add_field(ui.streamField());
	stream.df.onchange = () => refresh();
	page.set_secondary_action(__("Refresh"), () => refresh(), "refresh");
	page.set_primary_action(__("Request Rotation"), () => {
		const selectedStream = stream.get_value();
		const dialog = new frappe.ui.Dialog({
			title: __("Request Rotation"),
			fields: [{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
			primary_action_label: __("Request Rotation"),
			primary_action: async ({ reason }) => {
				const values = await ui.management("request_rotation", { stream: selectedStream, reason });
				dialog.hide();
				if (selectedStream === stream.get_value()) {
					latestRequest++;
					render(values);
				}
			},
		});
		dialog.show();
	});
	wrapper.refresh_audit_rotation = refresh;
};

frappe.pages["audit-rotation"].on_page_show = (wrapper) => wrapper.refresh_audit_rotation();
