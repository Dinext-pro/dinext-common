frappe.ready(() => {
	const button = document.getElementById("request-personal-export");
	button.addEventListener("click", () => {
		button.disabled = true;
		frappe.call({
			method: "dinext_common.infosec.privacy_export.request_export",
			type: "POST",
			callback: () => window.location.reload(),
			always: () => { button.disabled = false; },
		});
	});
});
