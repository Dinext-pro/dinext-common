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
					expect(Number(dialog.get_value("provider_days"))).to.eq(30);
					expect(Number(dialog.get_value("provider_items"))).to.eq(6);
					expect(dialog.get_value("border")).to.eq("line");
					expect(Boolean(dialog.get_value("auto_height"))).to.eq(true);
					const options = Array.from(dialog.get_field("provider_category").$input[0].options);
					expect(options[0].value).to.eq("");
					expect(options.map((option) => option.label)).not.to.include("[object Object]");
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

	describe("Widget settings", () => {
		afterEach(() => {
			if (fixture) cy.task("myCompanyResetSharedLayout", fixture.run, { timeout: 180000 });
		});

		it("saves the publication scope and applies it on subsequent pages", () => {
			open("viewer");
			editShared();
			const card = defaultWidget("company-news");
			const edit = () => cy.get(`${card} .dx-controls [aria-label="Edit"]`).click();
			edit();
			cy.viewport(390, 844);
			cy.window().then((win) => win.frappe.ui.set_theme("dark"));
			cy.get("html").should("have.attr", "data-theme", "dark");
			for (const [field, title] of [["categories", fixture.topic], ["publication_kinds", fixture.bulletin_kind]]) {
				const control = `.modal.show .multiselect-list[data-fieldname="provider_${field}"]`;
				cy.get(`${control} > [data-toggle="dropdown"]`).should(($toggle) => {
					const column = $toggle.closest(".control-input")[0];
					expect($toggle[0].getBoundingClientRect().width).to.be.closeTo(column.clientWidth, 1);
					expect($toggle.find(".status-text").text()).to.eq("Select");
				}).click();
				cy.get(`${control} > .dropdown-menu`).should("be.visible").and(($menu) => {
					const { left, right } = $menu[0].getBoundingClientRect();
					expect(left).to.be.at.least(0);
					expect(right).to.be.at.most($menu[0].ownerDocument.documentElement.clientWidth);
				});
				cy.get(`${control} .dropdown-input-wrapper input`).type(title);
				cy.contains(`${control} .selectable-item`, title).click();
				cy.contains(`${control} .selectable-item.selected`, title).should("be.visible");
				cy.get(".modal.show .modal-title").click();
			}
			cy.viewport(Cypress.config("viewportWidth"), Cypress.config("viewportHeight"));
			cy.window().then((win) => win.cur_dialog.set_values({
				provider_categories: [fixture.topic, fixture.second_topic],
				provider_publication_kinds: [fixture.bulletin_kind],
			}));
			cy.get(".modal.show .modal-footer .btn-primary").click();
			cy.contains(".dx-toolbar button", "Save").click();
			cy.get(".dx-toolbar").should("not.exist");
			cy.intercept("GET", "**/api/method/dinext_common.portal.editorial.get_published_articles_page*").as("filteredPage");
			cy.reload();
			cy.get(card).should("contain.text", fixture.shared_article).and("not.contain.text", fixture.addressed_article);
			cy.get(card).then(($card) => {
				$card.find(".dx-news-more").get(0)?.click();
			});
			cy.wait("@filteredPage").then(({ request }) => {
				const query = new URL(request.url).searchParams;
				expect(JSON.parse(query.get("categories"))).to.have.members([fixture.topic, fixture.second_topic]);
				expect(JSON.parse(query.get("publication_kinds"))).to.deep.eq([fixture.bulletin_kind]);
			});
			cy.get(card).should("contain.text", fixture.last_article);
			editShared();
			edit();
			cy.window().its("cur_dialog").should((dialog) => {
				expect(dialog?.has_field("provider_categories")).to.eq(true);
			}).then((dialog) => {
				expect(dialog.get_value("provider_categories")).to.have.members([fixture.topic, fixture.second_topic]);
				expect(dialog.get_value("provider_publication_kinds")).to.deep.eq([fixture.bulletin_kind]);
				return dialog.set_values({ provider_categories: [], provider_publication_kinds: [] });
			});
			cy.get(".modal.show .modal-footer .btn-primary").click();
			cy.contains(".dx-toolbar button", "Save").click();
			cy.get(".dx-toolbar").should("not.exist");
			cy.get(card).should("contain.text", fixture.addressed_article);
		});

		it("publishes recent appointments only to readers with access to the HR document", () => {
			expect(fixture.appointment_title).to.be.a("string");
			open("event_editor");
			editShared();
			openSettings("portal_new_appointments", "New Appointments");
			cy.window().its("cur_dialog").should((dialog) => {
				expect(dialog?.has_field("provider_sources")).to.eq(true);
			}).then((dialog) => {
				expect(dialog.get_field("provider_sources").df.options.map(({ value }) => value))
					.to.include("Employee Promotion");
				return dialog.set_values({
					provider_sources: ["Employee Promotion"], provider_change_fields: ["designation"],
					provider_items: 2, provider_days: 7, disabled: 0, roles: [fixture.event_role],
				});
			});
			cy.contains(".modal.show:has([data-fieldname=title]) button.btn-primary:visible", "Add Widget").click();
			cy.get(".dx-catalog").should("not.exist");
			cy.contains(".dx-toolbar button", "Save").click();
			cy.get(".dx-toolbar").should("not.exist");
			const card = widget("portal_new_appointments");
			open("viewer");
			cy.get(card).should("contain.text", "Алина Сафронова")
				.and("contain.text", fixture.appointment_title)
				.and("not.contain.text", "Вера Третьякова");
			for (const theme of ["dark", "light"]) {
				cy.window().then((win) => win.frappe.ui.set_theme(theme));
				cy.get("html").should("have.attr", "data-theme", theme);
				cy.get(card).should("contain.text", fixture.appointment_title);
			}
			open("restricted");
			cy.get(card).should("contain.text", "За выбранный период новых назначений нет")
				.and("not.contain.text", "Алина Сафронова");
			cy.request({
				url: "/api/method/dinext_common.portal.organization_chart.get_employee_context",
				qs: { employee: fixture.alina },
			}).its("body.message.person.name").should("eq", "Алина Сафронова");
		});
	});

	it("A reader opens My Company", () => {
		cy.viewport(1440, 900);
		open("restricted");
		cy.get(".desk-sidebar").contains("Моя компания").should("exist");
		cy.window().then((win) => win.frappe.ui.set_theme("light"));
		cy.get("html").should("have.attr", "data-theme", "light");
		cy.get(defaultWidget("company-news")).should("contain.text", "Новости компании");
		cy.get(defaultWidget("company-news")).find('.dx-news-list[data-layout="bento"][data-size="S"]')
			.should("be.visible");
		cy.get(defaultWidget("company-news")).closest(".grid-stack-item").should("have.class", "dx-fit-height");
		cy.get(defaultWidget("company-news")).should(($news) => {
			const title = $news.find("h3.widget-title")[0];
			const other = Cypress.$(defaultWidget("company-anniversaries") + " h3")[0];
			expect(getComputedStyle(title).fontSize).to.equal(getComputedStyle(other).fontSize);
			expect(getComputedStyle(title.closest(".widget")).borderRadius)
				.to.equal(getComputedStyle(other.closest(".widget")).borderRadius);
		});
		cy.contains(defaultWidget("company-org-chart"), "Оргструктура")
			.should("have.attr", "href", chart)
			.focus()
			.should("have.focus");
		cy.contains(defaultWidget("company-news") + " button", "Все новости").should("not.exist");
		cy.get(defaultWidget("company-news")).should(($news) => {
			const org = Cypress.$(defaultWidget("company-org-chart"))[0];
			const occasions = Cypress.$(defaultWidget("section-company-occasions"))[0];
			expect($news[0].getBoundingClientRect().top).to.be.closeTo(org.getBoundingClientRect().top, 1);
			expect($news[0].getBoundingClientRect().right).to.be.at.most(
				occasions.getBoundingClientRect().left
			);
		});
		cy.window().then((win) => win.frappe.ui.set_theme("dark"));
		cy.get("html").should("have.attr", "data-theme", "dark");
		cy.viewport(390, 880);
		cy.get(defaultWidget("company-news") + ", " + defaultWidget("company-org-chart")).should(($widgets) => {
			expect($widgets).to.have.length(2);
			for (const widget of $widgets) expect(widget.getBoundingClientRect().right).to.be.at.most(391);
		});
		cy.contains(defaultWidget("company-news") + " a", fixture.shared_article)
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

	it("A reader scrolls through company news", () => {
		const news = defaultWidget("company-news");
		cy.viewport(1440, 640);
		cy.intercept("GET", "**/api/method/dinext_common.portal.editorial.get_published_articles_page*")
			.as("nextArticles");
		open("restricted");
		cy.contains(news + " .dx-news-entry", fixture.covered_article).should("contain.text", "Bulletin details 0")
			.find("img.dx-news-image").should(($image) => {
				expect($image[0].naturalWidth).to.be.greaterThan(0);
			});
		cy.contains(news + " .dx-news-entry", fixture.shared_article).find("img").should("not.exist");
		cy.get(news + " .dx-news-entry").should("have.length", fixture.page_size);
		cy.get(".modal.show").should("not.exist");
		// Let the dashboard measure the feed before scrolling the page.
		cy.get(news).should(([$news]) => {
			const cell = $news.closest(".grid-stack-item-content");
			expect(cell.scrollHeight).to.be.at.most(cell.clientHeight + 1);
		}).then(([$news]) => {
			const before = $news.getBoundingClientRect().height;
			$news.querySelector(".dx-news-more").scrollIntoView({ block: "center", behavior: "instant" });
			cy.wait("@nextArticles", { requestTimeout: 10000 }).its("response.statusCode").should("eq", 200);
			cy.contains(news + " .dx-news-entry", fixture.last_article).should("contain.text", "Bulletin details");
			cy.get(news).should(($updated) => {
				const links = [...$updated.find(".dx-news-entry")].map((node) => node.href);
				expect(new Set(links).size).to.equal(links.length);
				expect($updated.text()).not.to.contain(fixture.foreign_article);
				expect($updated[0].getBoundingClientRect().height).to.be.greaterThan(before);
				const cell = $updated[0].closest(".grid-stack-item-content");
				expect(cell.scrollHeight).to.be.at.most(cell.clientHeight + 1);
			});
		});
		cy.viewport(390, 800);
		cy.get(news + " .dx-news-list").should("have.attr", "data-columns", "1");
		cy.get(defaultWidget("company-anniversaries")).scrollIntoView().should("be.visible");
	});

	it("A reader customizes Company News", () => {
		const api = "dinext_common.dinext_dashboard.api.";
		const workspace = "My Company";
		const news = defaultWidget("company-news");
		const save = (patch, reset) => cy.call(api + "get_dashboard", { workspace })
			.its("body.message.revision")
			.then((revision) => cy.call(api + "save_layout", { workspace, revision, patch, reset }));
		cy.viewport(1440, 900);
		open("restricted");
		save({ "company-news": { auto_height: false, h: 5, options: JSON.stringify({ items: 2 }) } }, 0);
		cy.reload();
		cy.get(news + ' .dx-news-list[data-layout="list"] li').should("have.length", 2);
		cy.get(news).closest(".grid-stack-item").should("not.have.class", "dx-fit-height");
		cy.get(news + " .dx-news-more").should("not.exist");
		save({}, 1);
		cy.reload();
		cy.get(news + ' .dx-news-list[data-layout="bento"][data-size="S"]').should("exist");
		cy.get(news).closest(".grid-stack-item").should("have.class", "dx-fit-height");
	});

	describe("My Company mobile shortcuts", () => {
		const api = "dinext_common.dinext_dashboard.api.";
		const workspaceName = "My Company";
		const group = `${dashboard} .dx-mobile-shortcuts`;
		const names = ["Оргструктура", "Документы и правила", "Календарь", "Куда обратиться"];
		const shortcuts = ["documents", "calendar", "support"].map((key) => `user-my-company-${key}`);
		const selector = ["company-org-chart", ...shortcuts].map(defaultWidget).join(", ");

		function getDashboard() {
			return cy.call(api + "get_dashboard", { workspace: workspaceName }).its("body.message");
		}

		before(() => {
			cy.viewport(1440, 900);
			open("restricted");
			getDashboard().then(({ revision }) => {
				const patch = {
					"company-org-chart": { x: 0, y: 0, w: 3 },
					"company-news": { x: 0, y: 2 },
				};
				shortcuts.forEach((id, index) => {
					patch[id] = {
						kind: "navigation",
						title: names[index + 1],
						target_type: "URL",
						target: chart,
						icon: "file",
						density: "compact",
						x: (index + 1) * 3,
						y: 0,
						w: 3,
						h: 2,
					};
				});
				return cy.call(api + "save_layout", { workspace: workspaceName, revision, patch });
			});
		});

		after(() => {
			if (fixture)
				cy.task("myCompanyResetPersonalLayout", fixture.run, { timeout: 180000 });
		});

		function checkGrid() {
			cy.get(`${group} .dx-compact-tile > a`).should(($links) => {
				expect([...$links].map((link) => link.textContent.trim())).to.deep.eq(names);
				const boxes = [...$links].map((link) => {
					expect(link.getAttribute("href")).to.equal(chart);
					const title = link.querySelector(".dinext-workspace-hub__card-title");
					const label = title.querySelector(".dx-widget-heading-title") || title;
					expect(label.scrollWidth).to.be.at.most(label.clientWidth + 1);
					expect(label.scrollHeight).to.be.at.most(label.clientHeight + 1);
					return link.getBoundingClientRect();
				});
				expect(boxes[0].top).to.equal(boxes[1].top);
				expect(boxes[2].top).to.equal(boxes[3].top);
				expect(boxes[1].left).to.be.greaterThan(boxes[0].left);
				expect(boxes[2].top).to.be.greaterThan(boxes[0].bottom);
				expect(Math.min(...boxes.map(({ height }) => height))).to.be.at.least(44);
				const news = Cypress.$(defaultWidget("company-news"))[0].getBoundingClientRect();
				expect(news.top).to.be.greaterThan(boxes[3].bottom);
			});
		}

		it("A reader uses the leading shortcuts on a phone", () => {
			cy.viewport(390, 844);
			open("restricted");
			checkGrid();
			cy.viewport(320, 750);
			checkGrid();
			cy.contains(`${group} .dinext-workspace-hub__card-title`, names[1]).should(($title) => {
				const title = $title[0].querySelector(".dx-widget-heading-title") || $title[0];
				const range = title.ownerDocument.createRange();
				range.selectNodeContents(title);
				expect(range.getClientRects().length).to.be.greaterThan(1);
			});
			cy.get(`${group} .dx-compact-tile > a`).last().focus().should("have.focus").click();
			cy.location("pathname").should("eq", chart);
		});

		it("The viewport changes size while My Company is open", () => {
			cy.viewport(1440, 900);
			open("restricted");
			cy.get(group).should("not.exist");
			cy.viewport(390, 844);
			checkGrid();
			cy.viewport(1440, 900);
			cy.get(group).should("not.exist");
			cy.get(selector).should(($links) => {
				expect($links).to.have.length(4);
				expect(new Set([...$links].map((link) => link.getBoundingClientRect().top)).size).to.equal(1);
			});
		});

		it("The personal editor keeps the mobile shortcut grid", () => {
			cy.viewport(1440, 900);
			open("restricted");
			cy.get("#page-Workspaces .dx-dashboard-menu:visible").click();
			cy.window().then((win) =>
				cy.contains("#page-Workspaces .dropdown-item:visible", win.__("Customize for Me")).click()
			);
			cy.get(".dx-toolbar").should("be.visible");
			cy.viewport(390, 844);
			checkGrid();
			cy.get(`${group} .dx-compact-tile > .dx-controls`).should(($bars) => {
				expect($bars).to.have.length(4);
				for (const bar of $bars) {
					const tile = bar.parentElement.getBoundingClientRect();
					const label = bar.querySelector(".dx-controls-title").getBoundingClientRect();
					const button = bar.querySelector("button").getBoundingClientRect();
					expect(bar.getBoundingClientRect().top).to.be.closeTo(tile.top, 1);
					expect((label.top + label.bottom) / 2).to.be.closeTo((button.top + button.bottom) / 2, 1);
				}
			});
			cy.window().then((win) => {
				cy.get(`${group} .dx-controls button[aria-label="${win.__("Edit")}"]`).should("have.length", 4);
				cy.contains(".dx-toolbar button", win.__("Cancel")).click();
			});
			cy.get(".dx-toolbar").should("not.exist");
			checkGrid();
		});

		it("A reader scrolls through the mobile workspace", () => {
			const last = "user-my-company-final-link";
			cy.viewport(1440, 900);
			open("restricted");
			getDashboard().then(({ revision, widgets }) => {
				const news = widgets.find(({ id }) => id === "company-news");
				return cy.call(api + "save_layout", {
					workspace: workspaceName,
					revision,
					patch: {
						"company-news": {
							h: 2,
							options: JSON.stringify({ ...JSON.parse(news.options), show_all: 1 }),
						},
						[last]: {
							kind: "navigation",
							title: "Ресурсы компании",
							target_type: "URL",
							target: chart,
							x: 0,
							y: 40,
							w: 12,
							h: 16,
							density: "compact",
						},
					},
				});
			});
			cy.viewport(320, 750);
			cy.reload();
			cy.contains(defaultWidget("company-news") + " button", "Все новости").should(($footer) => {
				const footer = $footer[0];
				const cell = footer.closest(".grid-stack-item-content");
				expect(footer.getBoundingClientRect().bottom).to.be.at.most(cell.getBoundingClientRect().bottom);
				expect(cell.scrollHeight).to.be.at.most(cell.clientHeight + 1);
			});
			cy.get(`${dashboard} .dinext-workspace-hub > .dx-grid`).should(($grid) => {
				const grid = $grid[0];
				const cells = [...grid.children]
					.filter((tile) => tile.getClientRects().length)
					.map((tile) => tile.getBoundingClientRect())
					.sort((a, b) => a.top - b.top);
				expect(cells.length).to.be.at.least(3);
				for (let index = 1; index < cells.length; index++) {
					expect(cells[index].top - cells[index - 1].bottom).to.be.within(0, 24);
				}
				expect(grid.ownerDocument.documentElement.scrollWidth).to.be.at.most(321);
			});
			cy.get(defaultWidget(last)).should(($link) => {
				expect($link[0].getBoundingClientRect().height).to.be.at.most(88);
			}).scrollIntoView().should("be.visible").click();
			cy.location("pathname").should("eq", chart);
			cy.openDesk(workspace);
			cy.contains(defaultWidget("company-news") + " button", "Все новости").click();
			cy.location("pathname").should("include", "/app/corporate-news");
		});
	});

	it("A manager configures resource shortcuts", () => {
		const query = new URLSearchParams({ filters: JSON.stringify({ employee: [fixture.alina] }) });
		const destination = chart + "?" + query;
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
					title: "Directory resources", destination, border: "line", x: 3, y: 0, w: 3, h: 2,
				});
				expect(dialog.get_value("destination")).to.eq(destination);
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
		cy.window().should((win) => {
			const [navigation] = win.performance.getEntriesByType("navigation");
			expect(navigation.name).to.eq(new URL(destination, win.location.origin).href);
		});
	});

	it("A reader sees permitted employee occasions", () => {
		open("restricted");
		cy.contains(defaultWidget("company-anniversaries") + " .portal-employee-label", "Олег Антонов")
			.find(".portal-employee-avatar img").should("be.visible");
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
		cy.get(widget("portal_new_colleagues")).closest(".grid-stack-item").find(".dx-controls")
			.should("have.length", 2).find('button[title="Дублировать"]').should("not.exist");
		cy.get(defaultWidget("company-news")).closest(".grid-stack-item").find(".dx-controls")
			.find('button[title="Дублировать"]').should("exist");
		open("restricted");
		cy.intercept("**/api/method/dinext_common.portal.organization_chart.get_chart*").as(
			"filteredChart"
		);
		cy.contains(widget("portal_new_colleagues") + " .portal-employee-label", "Алина Сафронова")
			.find(".portal-employee-avatar img").scrollIntoView({ offset: { top: -120, left: 0 } })
			.should("be.visible");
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
		open("event_editor");
		editShared();
		configure("portal_upcoming_events", "Upcoming Company Events", { category: fixture.event_category });
		open("restricted");
		cy.get(widget("portal_upcoming_events"))
			.should("contain.text", "События компании")
			.and("contain.text", fixture.public_event)
			.and("not.contain.text", fixture.private_event);
		cy.contains(widget("portal_upcoming_events") + " a", fixture.public_event).find("time").click();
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
