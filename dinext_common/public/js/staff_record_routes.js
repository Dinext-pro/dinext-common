(() => {
	const types = {
		"staff-directory-entry": "directory",
		"staff-portal-resource": "resource",
		"staff-training-certificate": "certificate",
		"staff-leave-plan": "leave",
	};
	function translate() {
		if (!window.frappe?.boot?.dinext_standard_staff_records) return;
		const uri = window.location.pathname.split("/");
		if (!["app", "desk"].includes(uri[1]) || !types[uri[2]]) return;
		const kind = types[uri[2]];
		const item = uri[3] || "";
		const mode = ["list", "view"].includes(item.toLowerCase()) ? (uri[4] || "") : item;
		const target = "/app/staff-records/" + kind + (mode ? "/" + mode : "");
		window.location.replace(target + window.location.search + window.location.hash);
	}
	translate();
	if (window.frappe?.router?.on) frappe.router.on("change", translate);
	$(document).on("app_ready", translate);
})();
