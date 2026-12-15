const api = "dinext_common.dinext_dashboard.api.";
const title = "Dashboard UI " + Date.now();
const name = title + "-Administrator";
const sharedTitle = title + " Shared";
const path = "/app/private/" + title.toLowerCase().replaceAll(" ", "-");
const menu = (label) => {
	cy.contains("#page-Workspaces .page-actions button", "Dashboard").click();
	cy.contains("#page-Workspaces .dropdown-item:visible", label).click();
};

function drag(handle, dx, dy) {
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

describe("Dinext Dashboard", () => {
	beforeEach(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("be.visible");
	});

	after(() => {
		cy.login();
		cy.openDesk("/app/dinext");
		cy.call("frappe.desk.doctype.workspace.workspace.delete_page", {
			page: JSON.stringify({ name, public: 0, title }),
		});
		cy.call("frappe.desk.doctype.workspace.workspace.delete_page", {
			page: JSON.stringify({ name: sharedTitle, public: 1, title: sharedTitle }),
		});
	});

	it("keeps native pages opt-in and saves personal widgets without changing Workspace content", () => {
		cy.call("frappe.desk.doctype.workspace.workspace.new_page", {
			new_page: JSON.stringify({
				title,
				label: name,
				public: 0,
				for_user: "Administrator",
				content: "[]",
			}),
		});
		cy.openDesk(path);
		cy.get(".editor-js-container").should("be.visible");
		cy.get(".dinext-dashboard").should("not.exist");
		menu("Enable Dashboard");
		cy.get(".dinext-dashboard").should("be.visible");
		menu("Customize for Me");
		cy.contains(".dx-toolbar button", "Add Widget").click();
		cy.get(".dx-catalog").should("be.visible");
		cy.get(".modal.show [data-fieldname=search] input").type("Heading");
		cy.contains(".dx-card", "Heading").contains("Configure").click();
		cy.get(".modal.show:has([data-fieldname=title])")
			.last()
			.within(() => {
				cy.get("[data-fieldname=title] input").type("Personal heading");
				cy.get("[data-fieldname=accent] select").select("green");
				cy.get(".btn-primary").click();
			});
		cy.contains(".dinext-dashboard h4", "Personal heading").should("be.visible");
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
		cy.reload();
		cy.contains('.dx-widget[data-accent="green"] h4', "Personal heading").should("be.visible");
		menu("Customize for Me");
		cy.get('.dx-controls [aria-label="Duplicate"]').first().click();
		cy.get(".dinext-dashboard h4").should("have.length", 2);
		cy.get('.dx-controls [aria-label="Remove"]').first().click();
		cy.get(".dinext-dashboard h4").should("have.length", 1);
		cy.contains(".dx-toolbar button", "Cancel").click();
		cy.get(".dx-toolbar").should("not.exist");
		cy.call(api + "set_enabled", { workspace: name, enabled: 0 });
		cy.reload();
		cy.get(".editor-js-container").should("be.visible");
		cy.get(".dinext-dashboard").should("not.exist");
		cy.call(api + "set_enabled", { workspace: name, enabled: 1 });
		cy.reload();
		cy.contains(".dinext-dashboard h4", "Personal heading").should("be.visible");
	});

	it("inherits shared edits, keeps personal fields and resets one widget", () => {
		const workspace = sharedTitle;
		const update = (shared, fields) =>
			cy
				.call(api + "get_dashboard", { workspace, shared })
				.its("body.message.revision")
				.then((revision) =>
					cy.call(api + "save_layout", {
						workspace,
						shared,
						revision,
						patch: { "user-heading": fields },
					})
				);
		cy.call(api + "create_dashboard", { title: workspace, public: 1 });
		update(1, { kind: "header", title: "Initial heading", accent: "red" });
		update(0, { accent: "green" });
		update(1, { title: "Updated heading", accent: "blue" });
		cy.openDesk("/app/" + workspace.toLowerCase().replaceAll(" ", "-"));
		cy.contains('.dx-widget[data-accent="green"] h4', "Updated heading").should("be.visible");
		menu("Customize for Me");
		cy.get('.dx-controls [aria-label="Reset Widget"]').click();
		cy.contains('.dx-widget[data-accent="blue"] h4', "Updated heading").should("be.visible");
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
		cy.reload();
		cy.contains('.dx-widget[data-accent="blue"] h4', "Updated heading").should("be.visible");
	});

	it("exposes each navigation card individually and cancels editing", () => {
		cy.call(api + "get_dashboard", { workspace: "Dinext" })
			.its("body.message.widgets")
			.then((rows) => {
				const cards = rows.filter((r) => r.kind === "navigation");
				cy.call(api + "get_catalog", { workspace: "Dinext" })
					.its("body.message")
					.then((catalog) => {
						for (const row of cards)
							expect(catalog.some((item) => item.definition.ref === row.id)).to.be.true;
					});
				cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("have.length", cards.length);
				menu("Customize for Me");
				cy.get(".dx-grid .dx-grid").first().should("be.visible");
				cy.get(".dinext-dashboard .dinext-workspace-hub__card").should("have.length", cards.length);
				cy.get(".dx-grid .dx-grid .grid-stack-item")
					.first()
					.then(($item) => {
						const item = $item[0];
						item.scrollIntoView({ block: "center" });
						const { id, h } = item.gridstackNode;
						const board = item.ownerDocument.defaultView.frappe.workspace.dashboard;
						drag(item.querySelector(".dx-move"), item.clientWidth, 0);
						expect(board.patch[id].x).to.equal(1);
						drag(item.querySelector(".ui-resizable-se"), 0, 64);
						expect(board.patch[id].h).to.equal(h + 2);
					});
				cy.contains(".dx-toolbar button", "Cancel").click();
				cy.get(".dx-toolbar").should("not.exist");
			});
	});
});
