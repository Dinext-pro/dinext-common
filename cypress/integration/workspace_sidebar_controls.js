const duplicate = ".desk-sidebar .duplicate-page";
const section = ".desk-sidebar .standard-sidebar-section";
const parentItem = '.desk-sidebar [item-name="Dinext"]';
const menu = ".dinext-ws-rail-section > .list-sidebar.overlay-sidebar";
const content = ".page-container .layout-main-section-wrapper";
const deskRoutes = ["List/Task/List", "Form/Task/EXAMPLE", "query-report/Example", "custom-page"];
const hoverOpen = "dinext-ws-sidebar-hover-open";

function route(value) {
	cy.window().then((win) => {
		win.document.body.dataset.route = value === "Workspaces" ? "Workspaces/Dinext" : value;
		// The live sidebar is moved into the active page container by Dinext.
		const oldPage = win.document.querySelector(".page-container");
		const page = oldPage.cloneNode(false);
		page.dataset.pageRoute = value;
		page.id = value.startsWith("query-report/") ? "page-query-report" : "";
		page.append(...oldPage.childNodes);
		oldPage.replaceWith(page);
	});
}

function theme(value) {
	cy.document().then((doc) => { doc.documentElement.dataset.theme = value; });
}

function render() {
	cy.task("sidebarAssets").then((assets) => {
		cy.intercept("GET", "/__sidebar_acceptance", {
			headers: { "content-type": "text/html" },
			body: "<!doctype html><html><head></head><body></body></html>",
		});
		cy.visit("/__sidebar_acceptance");
		cy.window().then((win) => {
			win.__ = (value) => value;
			win.frappe = {
				standard_pages: {}, views: {}, utils: {},
				router: { slug: (value) => value.toLowerCase().replace(/ /g, "-") },
				provide(name) {
					let target = win;
					for (const part of name.split(".")) target = target[part] ||= {};
				},
			};
			win.eval(assets.jquery);
			win.eval(assets.utils);
			// Icons are decorative; item, action and expansion builders are unmodified.
			win.frappe.utils.icon = (name) => `<svg class="icon"><use href="#${name}"></use></svg>`;
			win.eval(assets.workspace);
			const doc = win.document;
			const style = doc.createElement("style");
			style.textContent = assets.deskCss + "\n" + assets.sidebarCss;
			doc.head.appendChild(style);
			doc.body.className = "dinext-ws-sidebar-collapsed dinext-ws-sidebar-hover-open";
			doc.body.dataset.route = "Workspaces/Dinext";
			doc.body.innerHTML = `
				<div class="sticky-top" style="height: var(--navbar-height)"></div>
				<div class="page-container" data-page-route="Workspaces">
					<div class="page-head"><div class="page-head-content"></div></div>
					<div class="container page-body">
						<div class="row layout-main">
							<div class="col-lg-2 layout-side-section dinext-ws-rail-section">
								<div class="list-sidebar overlay-sidebar">
									<div class="desk-sidebar"><div class="standard-sidebar-section"></div></div>
								</div>
							</div>
							<div class="col layout-main-section-wrapper">
								<div class="layout-main-section">Page content</div>
							</div>
						</div>
					</div>
				</div>`;
			const workspace = Object.create(win.frappe.views.Workspace.prototype);
			const item = { title: "Dinext", public: 1, is_editable: false, selected: true };
			const child = { title: "Development", parent_page: "Dinext", public: 1, is_hidden: 0 };
			Object.assign(workspace, {
				indicator_colors: ["green"], current_page: { name: "Dinext" },
				public_pages: [item, child], private_pages: [], is_read_only: true,
				duplicate_page: cy.stub().as("duplicateWorkspace"),
			});
			const $item = workspace.sidebar_item_container(item);
			const $control = $item.find(".sidebar-item-control");
			workspace.add_sidebar_actions(item, $control);
			workspace.add_drop_icon(item, $control, $item);
			$item.find(".sidebar-child-item").addClass("hidden").append("Child workspace");
			win.$(section).append($item);
		});
	});
}

function addOverflow() {
	cy.get(`${content} .layout-main-section`).invoke("css", "min-height", "1800px");
	cy.get(section).then(([list]) => {
		for (let index = 1; index <= 60; index++) {
			const item = list.ownerDocument.createElement("a");
			item.className = "standard-sidebar-item";
			item.style.minHeight = "36px";
			item.href = "/app/dinext";
			item.textContent = `Workspace ${index}`;
			list.append(item);
		}
	});
}

function wheelOverMenu(deltaY) {
	cy.get(menu).then(([element]) => {
		const win = element.ownerDocument.defaultView;
		const frame = window.parent.document.querySelector("iframe.aut-iframe");
		const frameRect = frame.getBoundingClientRect();
		const scale = frameRect.width / frame.offsetWidth;
		const menuRect = element.getBoundingClientRect();
		const x = frameRect.left + (menuRect.left + 24) * scale;
		const y = frameRect.top + (Math.max(menuRect.top, 110) + 80) * scale;

		return Cypress.automation("remote:debugger:protocol", {
			command: "Input.dispatchMouseEvent",
			params: { type: "mouseWheel", x, y, deltaY, deltaX: 0 },
		}).then(() => new Cypress.Promise((resolve) => {
			win.requestAnimationFrame(() => win.requestAnimationFrame(resolve));
		}));
	});
}

describe("Workspace sidebar controls", () => {
	beforeEach(render);

	it("hides duplication on desktop List, Form, report and Page in both themes", () => {
		for (const width of [992, 1440]) {
			cy.viewport(width, 900);
			for (const value of deskRoutes) {
				route(value);
				for (const mode of ["light", "dark"]) {
					theme(mode);
					cy.get(duplicate).should("exist").and("not.be.visible");
					cy.get(`${parentItem} .item-anchor`).should("be.visible").and("have.attr", "href", "/app/dinext");
					cy.get(`${parentItem} .drop-icon`).should("be.visible").click();
					cy.get(`${parentItem} .sidebar-child-item`).should("not.have.class", "hidden");
					cy.get(`${parentItem} .drop-icon`).click();
				}
			}
		}
	});

	it("keeps native visibility across a Workspace to Task list round trip", () => {
		cy.get(duplicate).should("not.be.visible");
		cy.get(section).invoke("addClass", "show-control");
		cy.get(duplicate).should("be.visible");
		route("List/Task/List");
		cy.get(duplicate).should("not.be.visible");
		cy.document().then((doc) => doc.body.classList.remove("dinext-ws-sidebar-hover-open"));
		cy.get(duplicate).should("not.be.visible");
		cy.document().then((doc) => doc.body.classList.add("dinext-ws-sidebar-hover-open"));
		route("Workspaces");
		cy.get(duplicate).should("be.visible");
		cy.get(section).invoke("removeClass", "show-control");
		cy.get(duplicate).should("not.be.visible");
	});

	it("preserves the workspace customization duplication action", () => {
		cy.get(section).invoke("addClass", "show-control");
		for (const mode of ["light", "dark"]) {
			theme(mode);
			cy.get(duplicate).should("be.visible").click();
		}
		cy.get("@duplicateWorkspace").should("have.been.calledTwice");
	});

	it("leaves native mobile behavior outside the desktop suppression", () => {
		cy.viewport(991, 900);
		cy.get(".overlay-sidebar").invoke("addClass", "opened");
		cy.get(section).invoke("addClass", "show-control");
		cy.get(duplicate).should("be.visible");
		route("List/Task/List");
		cy.get(duplicate).should("be.visible");
		cy.viewport(390, 844);
		cy.get(duplicate).should("be.visible");
	});

	it("keeps the menu and its scroll offset in place while Desk content scrolls", () => {
		addOverflow();
		for (const [width, height] of [[992, 600], [1440, 900]]) {
			cy.viewport(width, height);
			for (const value of deskRoutes) {
				route(value);
				cy.scrollTo("top");
				cy.get("body").invoke("removeClass", hoverOpen);
				cy.get(menu).invoke("scrollTop", 96);
				cy.get(menu).then(([element]) => {
					const top = element.getBoundingClientRect().top;
					const offset = element.scrollTop;
					expect(offset, "menu scrolled before the page").to.be.greaterThan(0);
					cy.scrollTo("bottom");
					cy.window().its("scrollY").should("be.greaterThan", 400);
					cy.get(menu).should(([current]) => {
						expect(current.getBoundingClientRect().top, value).to.be.closeTo(top, 1);
						expect(current.scrollTop).to.equal(offset);
					});
				});
				cy.get(content).then(([element]) => {
					const before = element.getBoundingClientRect();
					cy.get("body").invoke("addClass", hoverOpen);
					cy.get(menu).should(([sidebar]) => {
						const rect = sidebar.getBoundingClientRect();
						const hit = sidebar.ownerDocument.elementFromPoint(rect.left + 100, rect.top + 30);
						expect(sidebar.contains(hit), "flyout overlaps page content").to.equal(true);
						const after = element.getBoundingClientRect();
						expect(after.left).to.equal(before.left);
						expect(after.width).to.equal(before.width);
					});
				});
			}
		}
	});

	it("reveals the collapsed page header and form tabs while the global menu is open", () => {
		const header = ".page-container > .page-head";
		const formTabs = ".form-tabs-list";
		const layout = `${content} .layout-main-section`;
		addOverflow();

		cy.document().then((doc) => {
			const styles = doc.defaultView.getComputedStyle(doc.documentElement);
			const navbar = parseFloat(styles.getPropertyValue("--navbar-height"));
			const pageHeader = parseFloat(styles.getPropertyValue("--page-head-height"));

			for (const width of [992, 1440]) {
				cy.viewport(width, 650);
				for (const value of deskRoutes) {
					const isForm = value.startsWith("Form/");
					const closedPosition = value.startsWith("query-report/") ? "static" : "sticky";
					route(value);
					cy.get("body").invoke("removeClass", hoverOpen);
					cy.get(header).invoke("css", "top", "-15px");
					if (isForm) {
						cy.get(layout).invoke(
							"prepend",
							'<div class="form-tabs-list form-tabs-sticky-up">Form tabs</div>'
						);
					}
					cy.scrollTo(0, 240);
					cy.get(header).should("have.css", "top", "-15px");
					cy.get(header).should("have.css", "position", closedPosition);
					cy.get(menu).invoke("scrollTop", 72);

					cy.get("body").invoke("addClass", hoverOpen);
					cy.get(header).should(([element]) => {
						expect(element.getBoundingClientRect().top).to.be.closeTo(navbar, 1);
						expect(element.style.top).to.equal("-15px");
					});
					cy.window().its("scrollY").should("equal", 240);
					cy.get(menu).should(([element]) => expect(element.scrollTop).to.equal(72));
					if (isForm) {
						cy.get(formTabs).should("have.css", "top", `${navbar + pageHeader - 1}px`);
					}

					cy.get("body").invoke("removeClass", hoverOpen);
					cy.get(header).should("have.css", "top", "-15px");
					cy.get(header).should("have.css", "position", closedPosition);
					if (isForm) {
						cy.get(formTabs).should("have.css", "top", `${navbar - 1}px`);
						cy.get(formTabs).invoke("remove");
					}
				}
			}
		});

		cy.get("body").invoke("addClass", hoverOpen);
		route("Workspaces");
		cy.get(header).should("have.css", "top", "-15px");
		route("List/Task/List");
		cy.viewport(991, 650);
		cy.get(header).should("have.css", "top", "-15px");
	});

	it("contains native wheel scrolling in the menu, including at both edges", () => {
		route("List/Task/List");
		addOverflow();
		for (const width of [992, 1440]) {
			cy.viewport(width, 600);
			cy.scrollTo(0, 240);
			cy.window().its("scrollY").should("equal", 240);

			cy.get("body").invoke("removeClass", hoverOpen);
			cy.get(menu).invoke("scrollTop", 0);
			wheelOverMenu(160);
			cy.get(menu).should(([element]) => expect(element.scrollTop).to.be.greaterThan(0));
			cy.window().its("scrollY").should("equal", 240);

			cy.get("body").invoke("addClass", hoverOpen);
			cy.get(menu).invoke("scrollTop", 0);
			wheelOverMenu(-160);
			cy.window().its("scrollY").should("equal", 240);

			cy.get(menu).then(([element]) => { element.scrollTop = element.scrollHeight; });
			wheelOverMenu(160);
			cy.window().its("scrollY").should("equal", 240);
		}

		cy.get(`${content} .layout-main-section`).invoke("css", "min-height", "120px");
		cy.get(menu).then(([element]) => { element.scrollTop = element.scrollHeight; });
		cy.contains(`${menu} a`, /^Workspace 60$/).should(([last]) => {
			const panel = last.closest(menu).getBoundingClientRect();
			const item = last.getBoundingClientRect();
			const viewportBottom = last.ownerDocument.defaultView.innerHeight;
			expect(item.height).to.be.greaterThan(0);
			expect(item.top).to.be.at.least(Math.max(panel.top, 0));
			expect(item.bottom).to.be.at.most(Math.min(panel.bottom, viewportBottom));
		});
	});
});
