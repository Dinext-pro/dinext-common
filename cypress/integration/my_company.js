const workspace = "/app/my-company";
const chart = "/app/dinext-org-chart";
const dashboard = ".dinext-dashboard:visible";
const widget = (kind) => `${dashboard} [data-kind="${kind}"]`;
const defaultWidget = (name) => `${dashboard} [data-widget-id="${name}"]`;
const article = (name) => `/app/corporate-news/${encodeURIComponent(name)}`;
const resource = (name) => `/api/resource/Corporate%20News/${encodeURIComponent(name)}`;

describe("My Company in Desk", () => {
	let fixture;
	let draft;

	before(() => {
		cy.task("myCompanySeed", null, { log: false, timeout: 180000 }).then((data) => {
			fixture = data;
		});
	});

	after(() => {
		if (fixture)
			cy.task("myCompanyCleanup", [fixture.run, draft || null], { timeout: 180000 });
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

	function configure(kind, label, category) {
		cy.contains(".dx-toolbar button", "Add Widget").click();
		cy.get(".modal.show [data-fieldname=search] input").type(label);
		cy.contains(`.dx-card[data-kind="${kind}"]`, label).contains("Configure").click();
		cy.get(".modal.show:has([data-fieldname=title])")
			.last()
			.within(() => {
				cy.get("[data-fieldname=h] input:visible").clear().type("8");
				if (category) cy.get("[data-fieldname=provider_category] select:visible").select(category);
				cy.contains("button.btn-primary:visible", "Add Widget").click();
			});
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
		cy.get(".modal.show:has([data-fieldname=target_type])")
			.last()
			.within(() => {
				cy.get("[data-fieldname=title] input:visible").clear().type("Directory resources");
				cy.get("[data-fieldname=target_type] select:visible").select("URL");
				cy.get("[data-fieldname=destination] input:visible").type(chart);
				cy.get("[data-fieldname=border] select:visible").select("line");
				cy.get("[data-fieldname=x] input:visible").clear().type("3");
				cy.get("[data-fieldname=y] input:visible").clear().type("0");
				cy.get("[data-fieldname=w] input:visible").clear().type("3");
				cy.get("[data-fieldname=h] input:visible").clear().type("2");
				cy.contains("button.btn-primary:visible", "Add Widget").click();
			});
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

	it("A manager adds New Colleagues", () => {
		open();
		editShared();
		configure("portal_new_colleagues", "New Colleagues");
		open("restricted");
		cy.get(widget("portal_new_colleagues"))
			.should("contain.text", "Новые коллеги")
			.and("contain.text", "Алина Сафронова")
			.and("not.contain.text", "Вера Третьякова")
			.and("not.contain.text", "Николай Павлов");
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

	it("A manager adds Upcoming Events", () => {
		open();
		editShared();
		configure("portal_upcoming_events", "Upcoming Events", fixture.event_category);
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
		open("restricted");
		cy.intercept("GET", "**/api/method/frappe.desk.doctype.event.event.get_events*").as("calendar");
		cy.contains(widget("portal_upcoming_events") + " button", "Открыть календарь").click();
		cy.location("pathname").should("include", "/app/event/view/calendar");
		cy.wait("@calendar")
			.its("request.url")
			.then((url) => {
				const filters = JSON.parse(new URL(url).searchParams.get("filters"));
				expect(filters).to.deep.include(["Event", "event_category", "=", fixture.event_category]);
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
		cy.window()
			.should((win) => {
				expect(win.cur_frm.is_new()).to.be.falsy;
				expect(win.cur_frm.doc.company).to.be.falsy;
			})
			.then((win) => {
				draft = win.cur_frm.doc.name;
			});
	});
});
