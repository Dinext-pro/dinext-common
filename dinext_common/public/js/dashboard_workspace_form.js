frappe.ui.form.on("Workspace", {
	refresh(frm) {
		const widgets = frm.doc.__onload?.dinext_dashboard_widget_fields || [];
		// Desk hides empty tabs and keeps any unrelated fields on customized tabs.
		for (const { df } of frm.fields) {
			const hide = widgets.includes(df.fieldname);
			if (hide && !df.hidden) {
				df.dinext_dashboard_hidden = true;
				frm.toggle_display(df.fieldname, false);
			} else if (!hide && df.dinext_dashboard_hidden) {
				delete df.dinext_dashboard_hidden;
				frm.toggle_display(df.fieldname, true);
			}
		}
		if (widgets.length && frm.get_active_tab()?.is_hidden()) {
			frm.layout.tabs.find((tab) => !tab.is_hidden())?.set_active();
		}
		if (frm.doc.__onload?.dinext_dashboard_restrictions) {
			frm.add_custom_button(__("Dashboard Restrictions"), () => dashboardRestrictions(frm));
		}
	},
});

function dashboardRestrictions(frm) {
	const doc = frm.doc;
	const { values, revision } = doc.__onload.dinext_dashboard_restrictions;
	const check = (fieldname, label, description) => ({
		fieldname,
		fieldtype: "Check",
		label: __(label),
		default: Number(values[fieldname]),
		description: description && __(description),
	});
	frappe.prompt(
		[
			check(
				"lock_layout",
				"Prevent Layout Changes",
				"Fix widget positions, sizes and sections. Users can still change content and appearance."
			),
			check("lock_add", "Prevent Adding Widgets"),
			check("lock_remove", "Prevent Removing Widgets"),
			{
				fieldtype: "HTML",
				options: $("<p class='text-muted'>")
					.text(
						__(
							"Restrictions apply to personal views. Lifting a restriction restores the saved changes."
						)
					)
					.prop("outerHTML"),
			},
		],
		async (changes) => {
			doc.__onload.dinext_dashboard_restrictions = await dinext_common.dashboard.call(
				"set_dashboard_restrictions",
				{ workspace: doc.name, values: changes, revision }
			);
			frappe.show_alert({ message: __("Saved"), indicator: "green" });
		},
		__("Dashboard Restrictions"),
		__("Save")
	);
}
