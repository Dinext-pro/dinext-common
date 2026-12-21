export const api = "dinext_common.dinext_dashboard.api.";

export const menu = (label) => {
	cy.get("#page-Workspaces .dx-dashboard-menu:visible")
		.should("have.attr", "aria-label")
		.and("not.be.empty");
	cy.get("#page-Workspaces .dx-dashboard-menu:visible").click({ scrollBehavior: false });
	cy.contains("#page-Workspaces .dropdown-item:visible", label)
		.should(($item) => expect($item.find("svg use")).to.have.length(1))
		.click({ scrollBehavior: false });
};

export function drag(handle, dx, dy) {
	const win = handle.ownerDocument.defaultView;
	const box = handle.getBoundingClientRect();
	for (const [type, t] of [
		["mousedown", 0],
		["mousemove", 0.1],
		["mousemove", 0.6],
		["mousemove", 1],
		["mouseup", 1],
	]) {
		handle.dispatchEvent(
			new win.MouseEvent(type, {
				clientX: box.left + box.width / 2 + dx * t,
				clientY: box.top + box.height / 2 + dy * t,
				buttons: type === "mouseup" ? 0 : 1,
				bubbles: true,
				cancelable: true,
				view: win,
			})
		);
	}
}
