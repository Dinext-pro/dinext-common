// A navigation starts a pending visit. A successful, visible mount confirms it.
$(document).on("app_ready", () => {
	const tracked = new Set(frappe.boot.dinext_attendance);
	if (!tracked.size) return;
	let previous;
	let stop = () => {};

	function navigate() {
		const [page, name] = frappe.get_route() ?? [];
		const target = page === "Workspaces" && name !== "private" ? name : null;
		if (previous === target) return;
		previous = target;
		stop();
		if (!target) return;
		const observer = new MutationObserver(confirm);
		const deadline = setTimeout(() => stop(), 60000);
		stop = () => {
			clearTimeout(deadline);
			observer.disconnect();
			document.removeEventListener("visibilitychange", confirm);
		};

		function confirm() {
			const workspace = frappe.workspace;
			const current = workspace?._page;
			if (document.hidden || !current?.public || current.title !== target) return;
			if (!tracked.has(current.name)) return stop();
			const body = workspace.body?.[0];
			if (!body?.getClientRects().length || body.querySelector(".workspace-skeleton")) return;
			if (current.dinext_dashboard) {
				const board = workspace.dashboard;
				if (board?.name !== current.name || !board.view || board.editing || !board.host.isConnected) return;
			} else if (!workspace.page_data || !body.querySelector("#editorjs .codex-editor")) {
				return;
			}
			stop();
			const bytes = crypto.getRandomValues(new Uint8Array(16));
			bytes[6] = (bytes[6] & 15) | 64;
			bytes[8] = (bytes[8] & 63) | 128;
			const visit_id = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
			frappe.call({
				method: "dinext_common.portal.attendance.record_visit",
				args: { workspace: current.name, visit_id },
				type: "POST",
				quiet: true,
			});
		}
		observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-busy", "class"] });
		document.addEventListener("visibilitychange", confirm);
		confirm();
	}
	frappe.router.on("change", navigate);
	navigate();
});
