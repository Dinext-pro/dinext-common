import { articleBody, articleRoute, corporateNewsSite, feedbackPanel, readerMode } from "../support/corporate_news";

describe("Corporate News in Desk", () => {
	const { login, openDesk, chooseAction, expectTransition } = corporateNewsSite();
	const dashboard = "dinext_common.dinext_dashboard.api.";

	describe("Published Articles presentation", () => {
		const company = "My Company";
		const companyRoute = "/app/my-company";
		const firstWidget = '[data-news-widget="company-news"]:visible';
		const anotherWidget = '[data-news-widget="user-news-subtitles"]:visible';
		const list = firstWidget + " .dx-news-list";
		const dialog = ".modal.show:visible";
		let feed;

		before(() => {
			cy.task("corporateNewsWidgetSeed", null, { timeout: 180000 }).then((data) => { feed = data; });
		});

		function changeWidgets(changes, reset = 0) {
			return cy.call(dashboard + "get_dashboard", { workspace: company })
				.its("body.message.revision")
				.then((revision) => cy.call(dashboard + "save_layout", {
					workspace: company, revision, patch: changes, reset,
				}));
		}

		function definition(options) {
			return JSON.stringify({ category: feed.category, items: 7, ...options });
		}

		function useLayout(mode, size = "S") {
			return changeWidgets({
				"company-news": {
					options: definition({ display_mode: mode, card_size: size, show_image: 1, show_subtitle: 1 }),
					w: 12,
					h: 28,
				},
			}, 1);
		}

		function editWidget() {
			cy.get("#page-Workspaces .dx-dashboard-menu:visible").click();
			cy.window().then((win) => {
				cy.contains("#page-Workspaces .dropdown-item:visible", win.__("Customize for Me")).click();
				const tile = '.grid-stack-item.dx-tile-editing[gs-id="company-news"]';
				cy.get(`${tile} .dx-content.dx-loaded`).should("not.have.attr", "aria-busy");
				const edit = `${tile} .dx-widget-heading-line .dx-controls [aria-label="${win.__("Edit")}"]`;
				cy.get(edit).then(([$edit]) => $edit.scrollIntoView({ block: "center" }));
				cy.get(edit).click({ scrollBehavior: false });
			});
		}

		it("adds an image and subtitle in Desk and protects the attachment through approval", () => {
			login("author");
			openDesk(articleRoute(feed.draft.name));
			const subtitle = "У входа в главный корпус";
			cy.get('.page-container:visible [data-fieldname="subtitle"] input:visible').type(subtitle).blur();
			cy.intercept("POST", "**/api/method/frappe.desk.form.save.savedocs").as("coverSave");
			cy.get('.page-container:visible [data-fieldname="cover_image"] .btn-attach:visible').click();
			cy.get(dialog + ' input[type="file"]').selectFile("cypress/fixtures/corporate_news/cover.png", {
				force: true,
			});
			cy.contains(dialog + " button", /^Upload$/).click();
			cy.wait("@coverSave").its("response.statusCode").should("eq", 200);
			cy.window().its("cur_frm.doc.subtitle").should("eq", subtitle);
			cy.window().its("cur_frm.doc.cover_image").then((url) => {
				expect(url).to.match(/^\/private\/files\//);
				chooseAction("request");
				expectTransition("request");
				login("reader");
				cy.request({ url, failOnStatusCode: false }).its("status").should("be.oneOf", [403, 404]);
			});
			login("owner");
			openDesk(articleRoute(feed.draft.name));
			chooseAction("approve");
			expectTransition("approve");
			login("reader");
			openDesk(articleRoute(feed.draft.name));
			cy.get(readerMode + " .dinext-news-subtitle").should("have.text", subtitle);
			cy.get(readerMode + " .dinext-news-cover").should(($image) => {
				expect($image[0].naturalWidth).to.be.greaterThan(0);
				expect($image.attr("src")).to.include("?fid=");
			});
			cy.get(readerMode + " .dinext-news-date").should("be.visible");
			cy.get(articleBody).should("contain.text", "бронирования");
			cy.viewport(1280, 900);
			cy.get(readerMode + " .title-text").should("have.css", "font-size", "48px");
			cy.get(articleBody).should(([$body]) => {
				expect($body.getBoundingClientRect().width).to.be.at.most(720);
			});
			cy.viewport(390, 880);
			cy.get(readerMode + " .dinext-news-cover").should(([$cover]) => {
				expect($cover.getBoundingClientRect().right).to.be.at.most(390);
			});
		});

		it("loads older reviews under the article without changing the rating summary", () => {
			login("reader");
			openDesk(articleRoute(feed.rated.name));
			const cards = feedbackPanel + " .dinext-news-review";
			cy.get(cards).should("have.length", 5);
			cy.get(feedbackPanel + " .dinext-news-review-summary").should("contain.text", "6 ratings");
			cy.contains(feedbackPanel + " button", "More reviews").click();
			cy.get(cards).should("have.length", 6);
			cy.get(feedbackPanel + " .dinext-news-review-summary").should("contain.text", "6 ratings");
			cy.contains(feedbackPanel + " button", "More reviews").should("not.exist");
			cy.location("pathname").should("eq", articleRoute(feed.rated.name));
		});

		it("saves cover and subtitle preferences independently per widget", () => {
			login("reader");
			openDesk(companyRoute);
			changeWidgets({ "company-news": { options: definition({ display_mode: "list" }) } });
			openDesk(companyRoute);
			cy.get(list).should("have.attr", "data-layout", "list");
			cy.get(firstWidget).find(".dx-news-subtitle, .dx-news-image").should("not.exist");
			editWidget();
			const sizeField = dialog + ' .frappe-control[data-fieldname="provider_card_size"]';
			cy.get(sizeField).should("not.be.visible");
			cy.window().its("cur_dialog").then(async (form) => {
				expect(form.get_value("provider_categories")).to.deep.eq([feed.category]);
				await form.set_values({
					provider_display_mode: "cards",
					provider_card_size: "L",
					provider_show_image: 1,
					provider_show_subtitle: 0,
				});
			});
			cy.get(sizeField).should("not.have.class", "hide-control").scrollIntoView().should("be.visible");
			cy.contains(dialog + " button.btn-primary", "Apply").click();
			cy.contains(".dx-toolbar button", "Save").click();
			cy.get(".dx-toolbar:visible").should("not.exist");
			openDesk(companyRoute);
			cy.get(list).should("have.attr", "data-layout", "cards");
			cy.get(list).should("have.attr", "data-size", "L");
			cy.get(firstWidget + " .dx-news-image").should("exist");
			cy.get(firstWidget + " .dx-news-subtitle").should("not.exist");
			changeWidgets({
				"user-news-subtitles": {
					kind: "news_published", title: "Office news", w: 4, x: 8, y: 14, h: 12,
					options: definition({ show_subtitle: 1 }),
				},
			});
			openDesk(companyRoute);
			cy.get(anotherWidget + " .dx-news-subtitle").should("exist");
			cy.get(anotherWidget + " .dx-news-image").should("not.exist");
			cy.get(list).should("have.attr", "data-layout", "cards");
		});

		it("appends further publications when an unlimited masonry feed is scrolled", () => {
			login("reader");
			openDesk(companyRoute);
			changeWidgets({
				"company-news": {
					options: definition({ items: null, display_mode: "masonry" }),
					w: 12,
					h: 5,
				},
			}, 1);
			cy.intercept("GET", "**/api/method/dinext_common.portal.editorial.get_published_articles_page*")
				.as("nextPublications");
			openDesk(companyRoute);
			cy.get(list + " > li").should("have.length", 10);
			cy.get(firstWidget + " .dx-news-more").scrollIntoView();
			cy.wait("@nextPublications").then(({ request, response }) => {
				expect(JSON.parse(new URL(request.url).searchParams.get("categories"))).to.deep.eq([feed.category]);
				expect(response.statusCode).to.eq(200);
				expect(response.body.message.next_cursor).to.be.null;
			});
			cy.get(list + " > li").should("have.length", feed.total).and(($cells) => {
				const links = [...$cells].map((cell) => cell.querySelector("a").href);
				expect(new Set(links).size).to.eq(feed.total);
				expect($cells.last()[0].style.top).not.to.eq("");
			});
			cy.get(firstWidget + " .dx-news-more").should("not.exist");
		});

		it("opens the entire styled tile and shows optional rating summaries", () => {
			login("reader");
			openDesk(companyRoute);
			cy.get(firstWidget + " .dx-news-ratings").should("not.exist");
			editWidget();
			cy.window().its("cur_dialog").then((form) => form.set_values({
				provider_categories: [feed.category],
				provider_items: 7,
				provider_display_mode: "cards",
				provider_card_size: "S",
				provider_show_image: 1,
				provider_show_ratings: 1,
			}));
			cy.contains(dialog + " button.btn-primary", "Apply").click();
			cy.contains(".dx-toolbar button", "Save").click();
			cy.get(".dx-toolbar:visible").should("not.exist");
			cy.get(list).should("have.attr", "data-layout", "cards");
			const card = list + " .dx-news-entry";
			cy.get(card).first().should("have.attr", "href", articleRoute(feed.first.name));
			cy.get(card).first().find('[role="img"][aria-label="Pinned"], [role="img"][aria-label="Urgent"]')
				.should("have.length", 2)
				.find("use").should(($icons) => {
					for (const glyph of $icons) expect(glyph.getBBox().width).to.be.greaterThan(0);
				});
			cy.get(card).first().should("not.contain.text", "Pinned").and("not.contain.text", "Urgent");
			cy.window().then((win) => {
				cy.get(card).first().find(".dx-news-score").should("have.text", win.format_number(4, null, 2));
			});
			cy.get(card).first().find(".dx-news-rating-count").should("have.text", "(2)");
			cy.get(card).first().should("have.css", "background-color", "rgb(41, 59, 83)");
			cy.document().should((doc) => {
				const sheet = [...doc.styleSheets].find((style) =>
					style.href?.includes("dinext-published-articles.bundle")
				);
				const rule = [...(sheet?.cssRules ?? [])].find((rule) =>
					rule.selectorText?.includes(".dx-news-entry:is(:hover")
				);
				expect(rule?.style.boxShadow).to.include("inset");
			});
			cy.get(card).first().focus().should("be.focused");
			cy.get(card).first().find("img").click();
			cy.location("pathname").should("eq", articleRoute(feed.first.name));
		});

		it("adapts every mode to widget width, card size, language and theme", () => {
			login("reader");
			cy.viewport(1280, 900);
			openDesk(companyRoute);
			cy.window().then((win) => win.frappe.ui.set_theme("light"));
			cy.get("html").should("have.attr", "data-theme", "light");
			for (const mode of ["list", "cards", "masonry", "bento", "editorial"]) {
				useLayout(mode);
				openDesk(companyRoute);
				cy.get(list).should("have.attr", "data-layout", mode);
				cy.get(list + " .dx-news-title").first().should("have.text", feed.first.headline);
				cy.get(list + " > li").should("have.length", 7);
				cy.get(list + " > li").should(($cells) => {
					const first = $cells[0].getBoundingClientRect();
					const second = $cells[1].getBoundingClientRect();
					if (mode === "list") expect(second.top).to.be.greaterThan(first.top);
					else expect(second.left).to.be.greaterThan(first.left);
					if (mode === "bento" || mode === "editorial") expect(first.width).to.be.greaterThan(second.width);
				});
				cy.viewport(390, 880);
				cy.get(list + " > li").should(($cells) => {
					const [first, second] = [...$cells].map((cell) => cell.getBoundingClientRect());
					expect(Math.abs(second.left - first.left)).to.be.lessThan(2);
					expect(second.top).to.be.greaterThan(first.top);
					expect(first.right).to.be.at.most(391);
				});
				cy.viewport(1280, 900);
			}
			for (const [size, width] of [["S", 180], ["M", 240], ["L", 320]]) {
				useLayout("cards", size);
				openDesk(companyRoute);
				cy.get(list).should(($list) => {
					expect($list.attr("data-size")).to.eq(size);
					const first = $list.find("li")[0].getBoundingClientRect();
					expect(first.width).to.be.at.least(width);
				});
			}
			login("ru");
			openDesk(companyRoute);
			cy.window().then((win) => win.frappe.ui.set_theme("dark"));
			cy.get("html").should("have.attr", "data-theme", "dark");
			cy.get(list).should("be.visible");
			editWidget();
			cy.get(dialog + " [data-fieldname=provider_display_mode]")
				.should("contain.text", "Раскладка публикаций")
				.and("contain.text", "Кирпичная кладка");
		});

		it("loads only the selected assets and retries within the widget", () => {
			login("reader");
			openDesk(companyRoute);
			cy.get(list).should("be.visible");
			useLayout("editorial");
			cy.then(() => Cypress.automation("remote:debugger:protocol", { command: "Network.enable" }));
			cy.then(() => Cypress.automation("remote:debugger:protocol", {
				command: "Network.setCacheDisabled", params: { cacheDisabled: true },
			}));
			const requested = [];
			cy.intercept("GET", /dinext-news-layout-/, (request) => {
				requested.push(request.url);
				if (requested.length === 1) request.reply({ statusCode: 503, body: "" });
				else request.continue();
			});
			openDesk(companyRoute);
			cy.contains('[data-widget-id="company-news"] button', "Retry").click();
			cy.get(list).should("have.attr", "data-layout", "editorial");
			cy.then(() => {
				expect(requested).to.have.length(2);
				expect(requested.every((url) => url.includes("dinext-news-layout-editorial.bundle"))).to.be.true;
			});
			editWidget();
			cy.window().its("cur_dialog").then((form) => form.set_value("provider_display_mode", "masonry"));
			cy.contains(dialog + " button.btn-primary", "Apply").click();
			cy.get(list).should("have.attr", "data-layout", "masonry");
			cy.then(() => {
				const masonry = requested.filter((url) => url.includes("dinext-news-layout-masonry.bundle"));
				expect(masonry).to.have.length(2);
				expect(masonry.some((url) => url.endsWith(".js"))).to.be.true;
				expect(masonry.some((url) => url.endsWith(".css"))).to.be.true;
			});
		});
	});
});
