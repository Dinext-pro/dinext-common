const page = "#body > .page-container:visible";
const header = `${page} > .page-head`;
const menu = `${page} .dinext-ws-rail-section > .list-sidebar.overlay-sidebar`;
const openClass = "dinext-ws-sidebar-hover-open";

function movePointerTo([element]) {
	const win = element.ownerDocument.defaultView;
	const frame = win.parent.document.querySelector("iframe.aut-iframe");
	const frameRect = frame.getBoundingClientRect();
	const bounds = element.getBoundingClientRect();
	const scale = frameRect.width / frame.offsetWidth;
	return Cypress.automation("remote:debugger:protocol", {
		command: "Input.dispatchMouseEvent",
		params: {
			type: "mouseMoved",
			x: frameRect.left + (bounds.left + bounds.width / 2) * scale,
			y: frameRect.top + (bounds.top + Math.min(bounds.height / 2, 30)) * scale,
		},
	});
}

describe("Global sidebar on Desk", () => {
	it("reveals the Task list header on hover after scrolling and restores it on leave", () => {
		cy.login();
		cy.openDesk("/app/task");
		cy.get(`${menu} > .desk-sidebar`).should("be.visible");
		cy.get(".navbar").then(movePointerTo);
		cy.get("body").should("not.have.class", openClass);

		// Exercise the real page scroll handler even on a CI site with no tasks.
		cy.get(`${page} .layout-main-section`).first().invoke("css", "min-height", "1800px");
		cy.scrollTo(0, 420);
		cy.window().its("scrollY").should("eq", 420);
		cy.get(header).should("have.css", "top", "-15px");

		cy.get(menu).should(([element]) => {
			expect(element.getBoundingClientRect().top, "menu stays in the viewport").to.be.at.least(0);
		}).then(movePointerTo);
		cy.get("body").should("have.class", openClass);
		cy.get(header).should(([element]) => {
			const win = element.ownerDocument.defaultView;
			const navbarHeight = parseFloat(win.getComputedStyle(element).getPropertyValue("--navbar-height"));
			expect(element.getBoundingClientRect().top, "header below the navbar").to.be.closeTo(navbarHeight, 1);
		});
		cy.window().its("scrollY").should("eq", 420);

		cy.get(".navbar").then(movePointerTo);
		cy.get("body").should("not.have.class", openClass);
		cy.get(header).should("have.css", "top", "-15px");
		cy.window().its("scrollY").should("eq", 420);
	});
});
