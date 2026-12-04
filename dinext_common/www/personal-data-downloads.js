frappe.ready(() => {
	const button = document.getElementById("request-personal-export");
	button.addEventListener("click", () => {
		frappe.call({
			method: "dinext_common.infosec.privacy_export.request_export",
			type: "POST",
			btn: button,
			callback: () => window.location.reload(),
		});
	});
});
