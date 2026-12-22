// Copyright (c) 2026, Dinext and contributors
// For license information, please see license.txt

(() => {
	function audit_protected_form_reopens() {
		const prototype = frappe.views?.FormFactory?.prototype;
		const protected_doctypes = new Set(frappe.boot?.dinext_audit_protected_doctypes || []);
		if (!prototype || !protected_doctypes.size) return;

		const show_doc = prototype.show_doc;
		prototype.show_doc = function (route) {
			const doctype = route[1];
			const name = route.slice(2).join("/");
			const cached = protected_doctypes.has(doctype) && frappe.get_doc(doctype, name);
			if (cached && !cached.__islocal) {
				// An existing document always goes through its native permission check again.
				frappe.model.remove_from_locals(doctype, name);
			}
			return show_doc.call(this, route);
		};
	}

	if (frappe.boot && frappe.views?.FormFactory) {
		audit_protected_form_reopens();
	} else {
		$(document).one("app_ready", audit_protected_form_reopens);
	}
})();
