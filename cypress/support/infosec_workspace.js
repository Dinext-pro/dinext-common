export const workspace = "/app/information-security";
export const card = ".dinext-workspace-hub__card";
export const sidebar = `.sidebar-item-container a[href="${workspace}"]`;

export function openWorkspace() {
	cy.openDesk("/app/dinext");
	cy.get(sidebar).scrollIntoView().click();
	cy.location("pathname").should("eq", workspace);
}

export function denied(method, args) {
	return cy.call(method, args, { failOnStatusCode: false }).then((response) => {
		expect(response.status).to.be.oneOf([403, 417]);
		expect(response.body.message).to.be.undefined;
	});
}
