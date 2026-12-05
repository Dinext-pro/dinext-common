{% include "dinext_common/public/js/infosec_audit_controls.js" %}

frappe.pages["audit-snapshots"].on_page_load = (wrapper) => {
	const ui = dinext_common.infosec_ui;
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Deletion Snapshots"), single_column: true });
	const snapshot = page.add_field({ fieldname: "snapshot_id", fieldtype: "Data", label: __("Snapshot ID"), reqd: 1 });
	const result = $("<pre class='mt-4 overflow-auto' aria-live='polite'></pre>").hide().appendTo(page.main);
	let latestRequest = 0;

	async function showSnapshot() {
		const request = ++latestRequest;
		const snapshotId = snapshot.get_value();
		result.empty().hide();
		if (!snapshotId) return;
		const data = await ui.management("read_snapshot", { snapshot_id: snapshotId });
		if (latestRequest === request && snapshot.get_value() === snapshotId) {
			result.text(JSON.stringify(data, null, 2)).show();
		}
	}

	page.set_primary_action(__("Open Snapshot"), showSnapshot, "search");
	wrapper.select_audit_snapshot = async () => {
		const snapshotId = frappe.route_options?.snapshot_id
			|| new URLSearchParams(window.location.search).get("snapshot_id");
		frappe.route_options = null;
		await snapshot.set_value(snapshotId || "");
		return showSnapshot();
	};
};

frappe.pages["audit-snapshots"].on_page_show = (wrapper) => wrapper.select_audit_snapshot();
