frappe.ready(() => {
	for (const button of document.querySelectorAll("button[data-policy][data-version]")) {
		button.addEventListener("click", () => {
			button.disabled = true;
			const {policy, version, action, revision} = button.dataset;
			frappe.call({
				method: "dinext_common.infosec.privacy_consent.set_decision",
				type: "POST",
				args: {policy, version, action, expected_revision: revision},
				callback: () => window.location.reload(),
				always: () => { button.disabled = false; },
			}).fail(() => {
				button.closest("section").querySelector('[role="alert"]').classList.remove("d-none");
			});
		});
	}
});
