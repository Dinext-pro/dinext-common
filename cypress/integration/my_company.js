const workspace = "/app/my-company";
const chart = "/app/dinext-org-chart";
const dashboard = ".dinext-dashboard:visible";
const widget = (kind) => `${dashboard} [data-kind="${kind}"]`;
const defaultWidget = (name) => `${dashboard} [data-widget-id="${name}"]`;
const article = (name) => `/app/corporate-news/${encodeURIComponent(name)}`;
const resource = (name) => `/api/resource/Corporate%20News/${encodeURIComponent(name)}`;

describe("My Company in Desk", () => {
	let fixture;

	before(() => {
		cy.task("myCompanySeed", null, { log: false, timeout: 180000 }).then((data) => {
			fixture = data;
		});
	});

	after(() => {
		if (fixture)
			cy.task("myCompanyCleanup", fixture.run, { timeout: 180000 });
	});

	function open(user = "viewer") {
		cy.login(fixture[user], fixture.password);
		cy.openDesk(workspace);
		cy.get(defaultWidget("company-news"), { timeout: 60000 }).should("be.visible");
	}

	function editShared() {
		cy.get("#page-Workspaces .dx-dashboard-menu:visible").click();
		cy.contains("#page-Workspaces .dropdown-item:visible", "Edit Shared Dashboard").click();
		cy.get(".dx-toolbar:visible").should("exist");
	}

	function openSettings(kind, label) {
		cy.contains(".dx-toolbar button", "Add Widget").click();
		cy.get(".modal.show .dx-catalog:visible").should("not.have.attr", "aria-busy");
		cy.get(".modal.show [data-fieldname=search] input").type(label);
		cy.contains(`.modal.show .dx-card[data-kind="${kind}"]`, label)
			.contains("button", "Configure")
			.click();
	}

	function configure(kind, label, { category, days, title, roles = [fixture.event_role] } = {}) {
		openSettings(kind, label);
		cy.window().its("cur_dialog")
			.should((dialog) => expect(dialog.has_field("h")).to.eq(true))
			.then(async (dialog) => {
				await dialog.set_value("h", 8);
				if (category) {
					await dialog.set_value("provider_category", category);
					expect(dialog.get_value("provider_category")).to.eq(category);
				}
				if (days) {
					expect(Boolean(dialog.get_value("disabled"))).to.eq(true);
					expect(Number(dialog.get_value("provider_days"))).to.eq(30);
					await dialog.set_values({
						title, provider_days: days, disabled: 0, roles,
					});
				}
			});
		cy.contains(".modal.show:has([data-fieldname=title]) button.btn-primary:visible", "Add Widget").click();
		cy.get(".dx-catalog").should("not.exist");
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
	}

	it("A reader opens My Company", () => {
		cy.viewport(1440, 900);
		open("restricted");
		cy.get(".desk-sidebar").contains("Моя компания").should("exist");
		cy.window().then((win) => win.frappe.ui.set_theme("light"));
		cy.get("html").should("have.attr", "data-theme", "light");
		cy.get(defaultWidget("company-news")).should("contain.text", "Новости компании");
		cy.get(defaultWidget("company-news")).find("li").should("have.length.at.most", 5);
		cy.contains(defaultWidget("company-org-chart"), "Оргструктура")
			.should("have.attr", "href", chart)
			.focus()
			.should("have.focus");
		cy.contains(defaultWidget("company-news") + " button", "Все новости").should("be.visible");
		cy.get(defaultWidget("company-news")).should(($news) => {
			const occasions = Cypress.$(defaultWidget("section-company-occasions"))[0];
			expect($news[0].getBoundingClientRect().right).to.be.at.most(
				occasions.getBoundingClientRect().left
			);
		});
		cy.window().then((win) => win.frappe.ui.set_theme("dark"));
		cy.get("html").should("have.attr", "data-theme", "dark");
		cy.viewport(390, 880);
		cy.get(defaultWidget("company-news")).should(($news) => {
			const org = Cypress.$(defaultWidget("company-org-chart"))[0];
			expect($news[0].getBoundingClientRect().top).to.be.greaterThan(
				org.getBoundingClientRect().top
			);
			expect($news[0].getBoundingClientRect().right).to.be.at.most(391);
		});
		cy.contains(defaultWidget("company-news") + " button", fixture.shared_article)
			.focus()
			.should("have.focus");
		cy.then(async () => {
			for (const type of ["rawKeyDown", "char", "keyUp"]) {
				await Cypress.automation("remote:debugger:protocol", {
					command: "Input.dispatchKeyEvent",
					params: {
						type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 13,
						text: type === "char" ? "\r" : "",
					},
				});
			}
		});
		cy.location("pathname").should("eq", article(fixture.shared_article));
	});

	it("A manager configures resource shortcuts", () => {
		open();
		cy.get(defaultWidget("company-news")).should("contain.text", "Company News");
		editShared();
		cy.contains(".dx-toolbar button", "Add Widget").click();
		cy.get(".modal.show [data-fieldname=search] input").type("Navigation Card");
		cy.contains('.dx-card[data-kind="navigation"]', "Navigation Card").contains("Configure").click();
		cy.window().its("cur_dialog")
			.should((dialog) => expect(dialog.has_field("destination")).to.eq(true))
			.then(async (dialog) => {
				await dialog.set_value("target_type", "URL");
				await dialog.set_values({
					title: "Directory resources", destination: chart, border: "line", x: 3, y: 0, w: 3, h: 2,
				});
				expect(dialog.get_value("destination")).to.eq(chart);
			});
		cy.contains(".modal.show:has([data-fieldname=destination]) button.btn-primary:visible", "Add Widget").click();
		cy.get(".dx-catalog").should("not.exist");
		cy.contains(".dx-toolbar button", "Save").click();
		cy.get(".dx-toolbar").should("not.exist");
		open("restricted");
		cy.contains(widget("navigation"), "Directory resources")
			.should("have.attr", "data-border", "line")
			.click();
		cy.location("pathname").should("eq", chart);
	});

	it("A reader sees permitted employee occasions", () => {
		open("restricted");
		cy.contains(defaultWidget("company-anniversaries"), "Олег Антонов").should("be.visible");
		cy.get(defaultWidget("company-birthdays")).should("not.exist");
		cy.task("myCompanyHideAnniversaries", fixture.run);
		cy.reload();
		cy.get(defaultWidget("company-news"), { timeout: 60000 }).should("be.visible");
		cy.get(defaultWidget("company-anniversaries")).should("not.exist");
	});

	it("A system manager configures independent New Colleagues widgets", () => {
		open("event_editor");
		editShared();
		configure("portal_new_colleagues", "New Colleagues", { days: 30, title: "New team members" });
		editShared();
		configure("portal_new_colleagues", "New Colleagues", { days: 1, title: "Joined today" });
		open("restricted");
		cy.contains(widget("portal_new_colleagues"), "New team members")
			.should("contain.text", "Алина Сафронова")
			.and("not.contain.text", "Вера Третьякова")
			.and("not.contain.text", "Николай Павлов");
		cy.contains(widget("portal_new_colleagues"), "Joined today")
			.should("not.contain.text", "Алина Сафронова");
		cy.screenshot("employee-event-periods", { capture: "viewport" });
		cy.get("#page-Workspaces .dx-dashboard-menu:visible").click();
		cy.contains("#page-Workspaces .dropdown-item:visible", "Настроить для себя").click();
		cy.get(".dx-toolbar:visible").should("exist");
		cy.get(widget("portal_new_colleagues")).siblings(".dx-controls")
			.should("have.length", 2).find('button[title="Дублировать"]').should("not.exist");
		cy.get(defaultWidget("company-news")).siblings(".dx-controls")
			.find('button[title="Дублировать"]').should("exist");
		open("restricted");
		cy.intercept("**/api/method/dinext_common.portal.organization_chart.get_chart*").as(
			"filteredChart"
		);
		cy.contains(widget("portal_new_colleagues") + " button", "Алина Сафронова").click();
		cy.location("pathname").should("eq", chart);
		cy.wait("@filteredChart")
			.its("request.url")
			.then((url) => {
				const filters = new URL(url).searchParams.get("filters");
				expect(JSON.parse(filters).employee).to.deep.eq([fixture.alina]);
			});
	});

	it("Uses Workspace access when an enabled employee event widget has no audience roles", () => {
		const kind = "portal_new_colleagues";
		const title = "Colleague events with optional roles";

		function expectPermittedColleagues() {
			cy.contains(widget(kind), title)
				.should("contain.text", "Алина Сафронова")
				.and("not.contain.text", "Николай Павлов");
		}

		function changeRoles(roles) {
			open("event_editor");
			editShared();
			cy.contains(`${dashboard} .dx-controls`, title)
				.find('[aria-label="Edit"]').click();
			cy.window().its("cur_dialog").should((dialog) => {
				expect(dialog.get_field("roles").df.description).to.eq("Leave empty to use the Workspace permissions.");
			}).then((dialog) => dialog.set_value("roles", roles));
			cy.contains(".modal.show:has([data-fieldname=roles]) button.btn-primary:visible", "Apply").click();
			cy.contains(".dx-toolbar button", "Save").click();
			cy.get(".dx-toolbar").should("not.exist");
		}

		open("event_editor");
		editShared();
		configure(kind, "New Colleagues", { days: 30, title, roles: [] });
		open("restricted");
		expectPermittedColleagues();

		changeRoles(["System Manager"]);
		open("restricted");
		cy.contains(widget(kind), title).should("not.exist");

		changeRoles([]);
		open("restricted");
		expectPermittedColleagues();
	});

	it("Birthday policy is a field of the widget settings", () => {
		open("event_editor");
		editShared();
		openSettings("portal_birthdays", "Birthdays");
		cy.window().its("cur_dialog").should((dialog) => {
			expect(dialog.has_field("provider_policy")).to.eq(true);
			expect(dialog.get_field("provider_policy").df.options).to.eq("Privacy Consent Policy");
			expect(Number(dialog.get_value("provider_days"))).to.eq(30);
			expect(Boolean(dialog.get_value("disabled"))).to.eq(true);
		});
		cy.screenshot("birthday-widget-policy", { capture: "viewport" });
	});

	it("A manager adds Upcoming Events", () => {
		open();
		editShared();
		configure("portal_upcoming_events", "Upcoming Events", { category: fixture.event_category });
		open("restricted");
		cy.get(widget("portal_upcoming_events"))
			.should("contain.text", "Ближайшие события")
			.and("contain.text", fixture.public_event)
			.and("not.contain.text", fixture.private_event);
		cy.contains(widget("portal_upcoming_events") + " button", fixture.public_event).click();
		cy.location("pathname").should(
			"eq",
			`/app/event/${encodeURIComponent(fixture.public_event)}`
		);
		cy.window().its("cur_frm.doc.name").should("eq", fixture.public_event);
		open("restricted");
		cy.intercept("GET", "**/api/method/frappe.desk.doctype.event.event.get_events*").as("calendar");
		cy.contains(widget("portal_upcoming_events") + " button", "Открыть календарь").click();
		cy.location("pathname").should("include", "/app/event/view/calendar");
		cy.wait("@calendar")
			.its("request.url")
			.then((url) => {
				const filters = JSON.parse(new URL(url).searchParams.get("filters"));
				const category = filters.find(([, field]) => field === "event_category");
				expect(category?.slice(0, 4)).to.deep.eq(["Event", "event_category", "=", fixture.event_category]);
			});
	});

	it("Company-scoped readers see shared and authorized news", () => {
		open("restricted");
		cy.get(defaultWidget("company-news"))
			.should("contain.text", fixture.shared_article)
			.and("contain.text", fixture.addressed_article)
			.and("not.contain.text", fixture.foreign_article);
		cy.request(resource(fixture.shared_article)).its("status").should("eq", 200);
		cy.request({ url: resource(fixture.foreign_article), failOnStatusCode: false })
			.its("status")
			.should("eq", 403);
		cy.request({
			url: "/api/method/frappe.utils.global_search.search",
			qs: { text: fixture.search, doctype: "Corporate News" },
		})
			.its("body.message")
			.should((rows) => {
				const names = rows.map(({ name }) => name);
				expect(names).to.include(fixture.shared_article);
				expect(names).to.include(fixture.addressed_article);
				expect(names).not.to.include(fixture.foreign_article);
			});
		cy.contains("[data-dinext-live-announcement]", fixture.shared_article).should(
			"be.visible"
		);
	});

	it("An author saves a company-wide draft", () => {
		open();
		cy.window().then((win) =>
			win.frappe.new_doc("Corporate News", {
				headline: fixture.draft,
				topic: fixture.topic,
				article: "<p>A company-wide draft.</p>",
			})
		);
		cy.window().its("cur_frm.doc.doctype").should("eq", "Corporate News");
		cy.window().then(async (win) => {
			await win.cur_frm.set_value("company", "");
			await win.cur_frm.save();
		});
		cy.window().should((win) => {
			expect(win.cur_frm.is_new()).not.to.be.ok;
			expect(win.cur_frm.doc.company).not.to.be.ok;
			expect(win.cur_frm.doc.docstatus).to.eq(0);
		});
	});
});
