frappe.listview_settings["Corporate News"] = {
	refresh(list) {
		const company = list.page.fields_dict.company;
		if (company) company.get_query = () => ({ ignore_user_permissions: false });
		if (list.can_create && !frappe.boot.read_only) {
			list.page.set_primary_action(__("Create Publication"), () => list.make_new_doc(), "add");
		}
	},
};
