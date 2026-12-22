import { actionsMenu, articleBody, articleRoute, corporateNewsSite, feedbackPanel, readerMode } from "../support/corporate_news";

const ARTICLE = "Corporate News";
const RATING = "Publication Rating";
const workspaceRail = `${readerMode} .dinext-ws-rail-section`;
const deskNavigation = `${workspaceRail} .desk-sidebar`;
const reviewDialog = ".modal.show.dinext-news-review-dialog:visible";
const releaseBanner = "[data-dinext-live-announcement]";
const announcementMethod = "**/api/method/dinext_common.portal.announcements.current*";
const resource = (type, name) => `/api/resource/${encodeURIComponent(type)}/${encodeURIComponent(name)}`;

function watchReaderFrames(win, name) {
	const frames = { reader: 0, incomplete: 0 };
	const visible = (element) => element?.getClientRects().length && win.getComputedStyle(element).visibility === "visible";
	const observe = () => {
		const frm = win.cur_frm;
		if (frm?.doctype === ARTICLE && frm.doc?.name === name && frm.doc.docstatus === 1
			&& win.frappe.get_route()[2] === name) {
			const page = frm.wrapper;
			if (visible(page?.querySelector(".page-head")) || visible(page?.querySelector(".std-form-layout"))) {
				const ready = page.classList.contains("dinext-news-reader")
					&& visible(page.querySelector('[data-fieldname="article"] .control-value'))
					&& visible(page.querySelector(".dinext-news-date"))
					&& !visible(page.querySelector('[data-fieldname="company"]'))
					&& !page.querySelector(".title-area.editable-title");
				frames[ready ? "reader" : "incomplete"]++;
			}
		}
		win.requestAnimationFrame(observe);
	};
	win.requestAnimationFrame(observe);
	return frames;
}

function expectReaderFrames(frames) {
	return cy.wrap(frames, { log: false }).should(({ reader, incomplete }) => {
		expect(reader, "visible reader frames").to.be.greaterThan(0);
		expect(incomplete, "frames with the standard or incomplete layout").to.eq(0);
	});
}

describe("Corporate News in Desk", () => {
	const { fixture, login, openDesk, openArticle, chooseAction, expectTransition, dismissKanbanNotices } = corporateNewsSite();

	function comment(text, visibility = "Visible to everyone") {
		const box = `${readerMode} .comment-box`;
		cy.get(`${box} select[name="visibility"]`).select(visibility);
		cy.get(`${box} [contenteditable="true"]:visible`).click().type(text);
		cy.get(`${box} .btn-comment:visible`).click();
	}

	let ratingRequest = 0;
	function waitForReview() {
		cy.window().its("cur_dialog").should((modal) => {
			expect(modal?.display).to.eq(true);
			expect(modal.$wrapper.hasClass("dinext-news-review-dialog")).to.be.true;
		});
	}

	function selectRating(text, stars, { edit = false, audience, keyboard = false } = {}) {
		const method = edit ? "set_value" : "insert";
		const alias = `saveRating${++ratingRequest}`;
		cy.intercept({ method: "POST", url: `**/api/method/frappe.client.${method}`, times: 1 }).as(alias);
		cy.contains(`${feedbackPanel} button`, edit ? "Edit review" : "Rate publication").click();
		waitForReview();
		if (audience) cy.get(reviewDialog).should("contain.text", audience);
		const slider = `${reviewDialog} [role="slider"]`;
		if (keyboard) {
			cy.get(slider).focus().trigger("keydown", { key: "End", eventConstructor: "KeyboardEvent" });
		} else {
			cy.get(`${slider} svg[data-rating="${stars}"]`).click("right");
		}
		cy.get(slider).should("have.attr", "aria-valuenow", String(stars));
		const field = `${reviewDialog} [data-fieldname="feedback"] textarea:visible`;
		cy.get(field).should("be.enabled").type(`{selectall}${text}`, { delay: 0 });
		cy.get(field).should("have.value", text);
		cy.contains(`${reviewDialog} .modal-footer .btn-primary`, "Save").click();
		return cy.wait(`@${alias}`).then(({ response }) => {
			expect(response.statusCode, response.body?.exception || "Rating saved").to.eq(200);
			return response.body.message.name;
		}).then((name) => {
			cy.get(reviewDialog).should("not.exist");
			cy.contains(`${feedbackPanel} .dinext-news-review`, text)
				.should("be.visible").and("have.attr", "data-rating-name", name);
			return cy.wrap(name, { log: false });
		});
	}

	it("opens a new article form before a discussion exists", () => {
		login("author");
		openDesk("/app/corporate-news");
		cy.intercept(
			"POST",
			"**/api/method/frappe_comment_xt.overrides.whitelist.comment.get_all_replies"
		).as("newArticleReplies");
		cy.get(".page-container:visible .page-head .primary-action:visible").click({
			scrollBehavior: false,
		});
		cy.wait("@newArticleReplies").then(({ response }) => {
			expect(response.statusCode).to.eq(200);
			expect(response.body.message).to.deep.eq({});
		});
		cy.window().should((win) => {
			expect(win.cur_frm.doctype).to.eq(ARTICLE);
			expect(Boolean(win.cur_frm.is_new())).to.eq(true);
		});
		cy.get(".modal.show:visible").should("not.exist");
		cy.get('.page-container:visible [data-fieldname="headline"] input:visible').should("be.enabled");
	});

	const dashboard = "dinext_common.dinext_dashboard.api.";
	const workspace = "News and Articles";
	const desk = "/app/news-and-articles";
	const reports = "frappe.desk.query_report.run";
	const plan = "Editorial Plan";
	const analytics = "Publication Analytics";
	const gaps = "Categories Without Publications";

	function widget(category, items = 5) {
		return cy.call(dashboard + "preview_widget", {
			workspace: "Dinext",
			definition: { kind: "news_published", options: JSON.stringify({ category, items }) },
		}).its("body.message.data");
	}

	it("keeps a long submitted title and attachment inside the reading column", () => {
		login("reader");
		const article = openArticle("private");
		for (const width of [1280, 390]) {
			cy.viewport(width, 900);
			cy.get(`${readerMode} .title-text`).should("have.text", article.headline);
			cy.get(`${articleBody} a[href$=".txt"]`).should("be.visible").and(([$link]) => {
				expect($link.getBoundingClientRect().right).to.be.at.most(width + 1);
			});
		}
	});

	it("keeps Desk navigation at its standard height when the article title wraps", () => {
		cy.viewport(1254, 550);
		login("reader");
		const article = fixture.articles.private;
		cy.intercept("GET", announcementMethod, {
			message: { headline: "Urgent Desk announcement", route: articleRoute(article.name), version: "reader-layout" },
		});
		const expectSidebarAtDeskOffset = () => {
			cy.get(deskNavigation).should(([$sidebar]) => {
				const doc = $sidebar.ownerDocument;
				const navbarBottom = doc.querySelector(".sticky-top").getBoundingClientRect().bottom;
				const headerHeight = parseFloat(doc.defaultView.getComputedStyle($sidebar).getPropertyValue("--page-head-height"));
				expect($sidebar.getBoundingClientRect().top, "top of the visible Desk navigation")
					.to.be.closeTo(navbarBottom + headerHeight, 2);
			});
		};

		openArticle("private");
		cy.get(releaseBanner).should("be.visible");
		expectSidebarAtDeskOffset();
		cy.get(`${readerMode} .layout-main-section > .page-head .title-text`).should("have.text", article.headline)
			.and(([$title]) => {
				const style = $title.ownerDocument.defaultView.getComputedStyle($title);
				expect($title.getBoundingClientRect().height).to.be.greaterThan(parseFloat(style.lineHeight) * 1.5);
			});
		cy.scrollTo(0, 120);
		expectSidebarAtDeskOffset();
		cy.get(`${releaseBanner} button`).click({ scrollBehavior: false });
		cy.get(releaseBanner).should("not.be.visible");
		expectSidebarAtDeskOffset();

		cy.window().then((win) => { win.frappe.set_route("Form", ARTICLE, fixture.articles.public.name); });
		cy.get(`${readerMode} .title-text`).should("have.text", fixture.articles.public.headline);
		expectSidebarAtDeskOffset();
		cy.get(workspaceRail).trigger("mouseover", { eventConstructor: "MouseEvent" });
		cy.get("body").should("have.class", "dinext-ws-sidebar-hover-open");
		cy.get(`${deskNavigation} .item-anchor[href="/app/dinext"]:visible`).click({ scrollBehavior: false });
		cy.location("pathname").should("eq", "/app/dinext");
	});

	it("filters the reader widget by category and omits drafts", () => {
		login("reader");
		openArticle("public");
		widget(fixture.category).then((data) => {
			expect(data.can_create).to.be.false;
			expect(data.items.map((r) => r.name)).to.have.members([
				fixture.articles.public.name, fixture.articles.private.name,
			]);
		});
		widget(fixture.category, 1).its("items").should("have.length", 1);
	});

	it("shows translated classification labels through native Desk links and the reader widget", () => {
		for (const [user, language] of [["reader", "en"], ["ru", "ru"]]) {
			login(user);
			openArticle("public");
			const { labels, kind, category } = fixture;
			widget(category).then(({ items }) => {
				expect(items[0].topic_label).to.eq(labels["category_" + language]);
			});
			cy.call("frappe.desk.search.search_link", {
				doctype: "Publication Kind",
				txt: labels["kind_" + language],
				filters: { disabled: 0 },
			}).its("body.message").should("deep.include", {
				value: kind, label: labels["kind_" + language], description: kind,
			});
		}
	});

	it("localizes titles in the standard category and kind lists and forms", () => {
		for (const language of ["en", "ru"]) {
			login("catalog-" + language);
			for (const [route, name, label] of [
				["corporate-news-category", fixture.category, fixture.labels["category_" + language]],
				["publication-kind", fixture.kind, fixture.labels["kind_" + language]],
			]) {
				openDesk("/app/" + route);
				cy.get(`.list-row-container a[data-name="${name}"]`).should("contain.text", label);
				openDesk("/app/" + route + "/" + encodeURIComponent(name));
				cy.window().its("cur_frm.doc.name").should("eq", name);
				cy.get(".page-head:visible .title-text:visible").should("contain.text", label);
			}
		}
	});

	it("uses localized classification labels in the editorial report", () => {
		login("owner");
		openArticle("public");
		for (const language of ["en", "ru"]) {
			cy.call(reports, {
				report_name: plan,
				filters: { topic: fixture.category, queue: "Published" },
				_lang: language,
			}).its("body.message.result").then((rows) => {
				expect(rows.find((row) => row.publication === fixture.articles.public.name)).to.include({
					topic_label: fixture.labels["category_" + language],
					publication_kind_label: fixture.labels["kind_" + language],
				});
			});
		}
	});

	it("requires a category owner when a manager enables a disabled category", () => {
		cy.login();
		openDesk("/app/corporate-news-category/" + encodeURIComponent(fixture.disabled_category));
		cy.window().its("cur_frm.doc.name").should("eq", fixture.disabled_category);
		cy.window().should((win) => {
			expect(win.cur_frm.doc.category_owner || "").to.eq("");
			expect(Boolean(win.cur_frm.get_field("category_owner").df.reqd)).to.eq(false);
		});
		cy.window().then((win) => win.cur_frm.set_value("disabled", 0));
		cy.window().should((win) => expect(Boolean(win.cur_frm.get_field("category_owner").df.reqd)).to.eq(true));
		cy.window().then((win) => {
			cy.call("frappe.client.save", { doc: win.cur_frm.doc }, { failOnStatusCode: false })
				.its("body.exc_type").should("eq", "MandatoryError");
		});
		cy.window().then((win) => win.cur_frm.set_value("category_owner", fixture.users.owner));
		cy.window().then((win) => win.cur_frm.save());
		cy.window().should((win) => expect(win.cur_frm.is_dirty()).to.eq(false));
	});

	it("keeps an existing widget filter when a rubric title is edited", () => {
		cy.login();
		openDesk("/app/corporate-news-category/" + encodeURIComponent(fixture.category));
		cy.window().its("cur_frm.doc.name").should("eq", fixture.category);
		const title = fixture.labels.category_en + " North";
		cy.get('.page-container:visible [data-fieldname="category_title"] input:visible')
			.clear().type(title);
		cy.intercept("POST", "**/api/method/frappe.desk.form.save.savedocs").as("saveCategory");
		cy.contains(".page-container:visible .primary-action:visible", "Save").click();
		cy.wait("@saveCategory").then(({ response }) => {
			expect(response.statusCode).to.eq(200);
			expect(response.body.docs[0]).to.include({ name: fixture.category, category_title: title });
		});
		widget(fixture.category).then(({ items }) => {
			expect(items.map((row) => row.name)).to.include(fixture.articles.public.name);
			expect(items[0].topic_label).to.eq(title);
		});
		cy.call("frappe.client.set_value", {
			doctype: "Corporate News Category", name: fixture.category,
			fieldname: "category_title", value: fixture.labels.category_en,
		});
	});

	it("keeps editorial creation separate from the published preview", () => {
		login("author");
		openDesk(desk);
		widget(fixture.category).then((data) => {
			expect(data.can_create).to.be.true;
			expect(data.items.map((r) => r.name)).not.to.include(fixture.articles.approval.name);
		});
		cy.contains(".dinext-dashboard", "Create Publication").should("be.visible");
	});

	it("keeps a personalized preview separate from the saved workspace", () => {
		login("author");
		openDesk(desk);
		const get = () => cy.call(dashboard + "get_dashboard", { workspace }).its("body.message");
		get().then(({ revision }) => {
			widget(fixture.category);
			get().its("revision").should("eq", revision);
		});
	});

	it("denies the editorial desk and analysis to a reader on direct requests", () => {
		login("reader");
		openArticle("public");
		cy.call(dashboard + "get_dashboard", { workspace }, { failOnStatusCode: false })
			.its("status").should("eq", 403);
		for (const name of [plan, analytics, gaps]) {
			cy.call(reports, { report_name: name }, { failOnStatusCode: false }).its("status").should("eq", 403);
		}
	});

	it("opens the matching plan from a counter and preserves the article route", () => {
		login("author");
		openDesk(desk);
		cy.get('[data-news-widget="news-count-drafts"] button').should("contain.text", "3").click();
		cy.window().its("frappe.query_report.report_name").should("eq", plan);
		cy.window().should((win) => {
			const report = win.frappe.query_report;
			expect(report.get_filter_value("queue")).to.eq("Drafts");
			expect(report.data.map((row) => row.publication)).to.include(fixture.articles.revision.name);
		});
	});

	it("shows permitted articles on the publication calendar without dragging submitted dates", () => {
		login("author");
		cy.intercept("**/api/method/dinext_common.portal.news_reports.calendar_events*").as("events");
		openDesk(desk);
		cy.contains('[data-widget-id="news-calendar"] .shortcut-widget-box', "Publication Calendar").click();
		cy.location("pathname").should("include", "/corporate-news/view/calendar");
		cy.wait("@events").then(({ response }) => {
			expect(response.statusCode).to.eq(200);
			expect(response.body.message.map(row => row.name)).to.include(fixture.articles.public.name);
		});
		cy.contains(".fc-event", fixture.articles.public.headline).should("not.have.class", "fc-draggable");
	});

	it("uses the active workflow and the saved publication kind settings", () => {
		login("author");
		openArticle("approval");
		cy.get('.page-container:visible [data-fieldname="publication_kind"] input:visible')
			.should("be.enabled").and("have.value", "");
		cy.call(dashboard + "get_dashboard", { workspace }).its("body.message.widgets").then((rows) => {
			expect(rows.some((row) => row.id === "news-activity")).to.be.true;
			expect(rows.some((row) => row.id === "news-links-settings")).to.be.false;
		});
	});

	it("opens editorial reports in one session with permitted navigation", () => {
		login("owner");
		openDesk(desk);
		cy.get('[data-news-widget="news-links-analytics"]').should("contain.text", gaps);
		cy.contains('[data-news-widget="news-links-analytics"] button', analytics).click();
		cy.window().should((win) => {
			const report = win.frappe.query_report;
			expect(report.report_name).to.eq(analytics);
			expect(report.data.map((row) => row.publication)).to.include(fixture.articles.public.name);
		});
		cy.window().then((win) => win.frappe.set_route("query-report", gaps));
		cy.window().its("frappe.query_report.report_name").should("eq", gaps);
	});

	it("does not record background loads or visits without opt-in", () => {
		login("reader");
		let calls = 0;
		cy.intercept("POST", "**/api/method/dinext_common.portal.news_reports.record_opening", (req) => {
			calls++;
			req.reply({ message: false });
		});
		openArticle("public");
		cy.get(articleBody).should("be.visible");
		cy.window().then((win) => win.cur_frm.refresh());
		cy.get(articleBody).should("be.visible").then(() => expect(calls).to.eq(0));
	});

	it("counts a visible route once across rerenders with a synthetic browser opt-in", () => {
		login("reader");
		const visits = [];
		cy.intercept("POST", "**/api/method/dinext_common.portal.news_reports.record_opening", (req) => {
			visits.push(req.body);
			req.reply({ message: true });
		}).as("opening");
		openArticle("public");
		cy.get(articleBody).should("be.visible");
		const show = () => cy.window().then((win) => {
			win.cur_frm.doc.__onload.record_openings = true;
			return win.cur_frm.script_manager.trigger("refresh");
		});
		show();
		cy.wait("@opening");
		show();
		cy.window().then((win) => new Cypress.Promise((done) => win.requestAnimationFrame(() => done())));
		cy.then(() => expect(visits).to.have.length(1));
		cy.window().then((win) => win.frappe.set_route("List", ARTICLE, "List"));
		cy.window().its("cur_list.doctype").should("eq", ARTICLE);
		cy.window().then((win) => win.frappe.set_route("Form", ARTICLE, fixture.articles.public.name));
		cy.get(articleBody).should("be.visible");
		show();
		cy.wait("@opening");
		cy.then(() => {
			expect(visits).to.have.length(2);
			expect(visits[1]).not.to.deep.eq(visits[0]);
		});
	});

	it("scopes publication metrics to managed articles and reports missing views", () => {
		login("author");
		openDesk(desk);
		cy.call(reports, { report_name: analytics, filters: { publication: fixture.articles.public.name } })
			.its("body.message").then(({ result, message }) => {
				expect(result).to.have.length(1);
				expect(result[0].openings).to.eq(null);
				expect(message).to.include("unavailable");
			});
		cy.call(reports, { report_name: gaps }, { failOnStatusCode: false }).its("status").should("eq", 403);
	});

	it("counts a category as covered for an overlapping article", () => {
		login("owner");
		openDesk(desk);
		cy.call(reports, { report_name: gaps, filters: { topic: fixture.category } })
			.its("body.message.result").should("be.empty");
	});

	it("sends a draft to its category owner and publishes the approved article", () => {
		login("author");
		const article = openArticle("approval");
		cy.get('.page-container:visible [data-fieldname="headline"] input:visible').should("have.value", article.headline);
		chooseAction("request");
		expectTransition("request");

		login("reader");
		cy.request({ url: resource(ARTICLE, article.name), failOnStatusCode: false }).its("status").should("eq", 403);

		login("owner");
		openDesk("/app/query-report/My%20Approvals");
		cy.window().its("frappe.query_report.data").should((rows) => {
			expect(rows.map((row) => row.reference_name)).to.include(article.name);
		});
		cy.get(`.report-wrapper a[href="${articleRoute(article.name)}"]:visible`).first().click();
		cy.location("pathname").should("eq", articleRoute(article.name));
		chooseAction("approve");
		expectTransition("approve");
		cy.window().its("cur_frm.doc.docstatus").should("eq", 1);

		login("reader");
		openArticle("approval");
		cy.get(articleBody).should("contain.text", "бронирования");
	});

	it("keeps the author on the revision route until the owner approves an updated draft", () => {
		login("author");
		const article = openArticle("revision");
		chooseAction("request");
		expectTransition("request");

		login("other");
		cy.request({ url: resource(ARTICLE, article.name), failOnStatusCode: false }).its("status").should("eq", 403);

		login("owner");
		openArticle("revision");
		cy.intercept("POST", "**/api/method/frappe.model.workflow.apply_workflow").as("returnNews");
		chooseAction("return");
		const dialog = ".modal:visible";
		cy.get(`${dialog} .modal-footer .btn-primary`).should("be.disabled");
		cy.get(`${dialog} textarea[data-fieldname="comment"]`).type("Добавьте порядок обращения к диспетчеру").blur();
		cy.contains(`${dialog} .modal-footer .btn-primary`, "Apply").should("be.enabled").click({ scrollBehavior: false });
		cy.wait("@returnNews").its("response.statusCode").should("eq", 200);
		expectTransition("return");
		cy.window().its("cur_frm.doc.docstatus").should("eq", 0);

		login("author");
		openArticle("revision");
		cy.get('.page-container:visible [data-fieldname="headline"] input:visible').type(" для сотрудников");
		cy.scrollTo("top", { ensureScrollable: false });
		cy.contains(".page-head:visible .primary-action:visible", "Save").click({ scrollBehavior: false });
		cy.window().should((win) => {
			expect(win.cur_frm.doc.headline).to.eq(article.headline + " для сотрудников");
			expect(win.cur_frm.doc.__unsaved).not.to.eq(1);
		});
		chooseAction("request");
		expectTransition("request");

		login("owner");
		openArticle("revision");
		chooseAction("approve");
		expectTransition("approve");
	});

	it("opens the installed getting-started article with its illustrations and guides", () => {
		cy.viewport(1280, 900);
		login("reader");
		openDesk(articleRoute("dinext-getting-started"));
		cy.get(`${readerMode} .title-text`).should("be.visible")
			.invoke("text").should("match", /Getting started with Dinext|Первые шаги в Dinext/);
		const image = (selector) => cy.get(selector).should(([$img]) => {
			expect($img.naturalWidth).to.be.greaterThan(0);
			expect($img.getBoundingClientRect().right).to.be.at.most($img.ownerDocument.defaultView.innerWidth);
		});
		image(`${readerMode} .dinext-news-cover`);
		image(`${articleBody} img[src$="/onboarding/desk-search.png"]`);
		cy.get(`${articleBody} a[href]`).should(($links) => {
			expect(Array.from($links, (link) => link.href)).to.deep.equal([
				"https://docs.dinext.ru/",
				"https://docs.dinext.ru/docs",
			]);
		}).each(($link) => cy.wrap($link).should("be.visible"));
		cy.viewport(390, 844);
		image(`${readerMode} .dinext-news-cover`);
		image(`${articleBody} img[src$="/onboarding/desk-search.png"]`);
	});

	it("opens a submitted article in reading mode and shows permitted native actions", () => {
		cy.viewport(1440, 960);
		const title = `${readerMode} .title-text`;
		const menuButton = `${readerMode} .menu-btn-group > button`;
		const cancelButton = `${readerMode} .standard-actions > .btn-secondary`;
		for (const user of ["reader", "author", "other", "owner"]) {
			login(user);
			const article = openArticle("public");
			cy.get(title).should("have.text", article.headline);
			cy.get(`${readerMode} .title-area`).should("not.have.class", "editable-title");
			cy.get(`${readerMode} .form-viewers`).should("not.be.visible");
			cy.get(articleBody).should("be.visible");
			cy.get(deskNavigation).should("be.visible");
			cy.get(`${readerMode} .dinext-news-date`).should("be.visible");
			cy.get(`${readerMode} .form-page [data-fieldname="company"]`).should("not.be.visible");
			cy.get(`${readerMode} .form-page [data-fieldname="article"] [contenteditable="true"]:visible`)
				.should("not.exist");
			cy.get(menuButton).should(user === "author" || user === "owner" ? "be.visible" : "not.be.visible");
			if (user === "owner") {
				cy.contains(cancelButton, "Cancel").should("be.visible");
			} else {
				cy.get(cancelButton).should("not.be.visible");
			}
		}
		cy.viewport(390, 844);
		cy.get(title).should("be.visible").and("have.css", "font-size", "28px");
		cy.get(menuButton).should("be.visible");
		cy.contains(cancelButton, "Cancel").should("be.visible");
		cy.get(articleBody).should(([$body]) => {
			expect($body.getBoundingClientRect().right).to.be.at.most($body.ownerDocument.defaultView.innerWidth);
		});
	});

	it("shows the reading layout from the first visible frame while form refresh waits", () => {
		login("author");
		const { name, headline } = fixture.articles.public;
		const expectFrames = (frames) => {
			cy.get(`${readerMode} .title-text`).should("have.text", headline);
			return expectReaderFrames(frames);
		};
		cy.intercept("GET", "**/api/method/frappe.desk.form.load.getdoctype*", (request) => {
			if (request.query.doctype !== ARTICLE) return;
			request.continue((response) => {
				const meta = response.body.docs?.find((doc) => doc.name === ARTICLE && doc.doctype === "DocType");
				if (!meta?.__js) return;
				meta.__js = `
					frappe.ui.form.on("Corporate News", {
						refresh(frm) {
							if (frm.doc.docstatus === 1) {
								return new Promise((resolve) => setTimeout(resolve, 400));
							}
						},
					});
				` + meta.__js;
			});
		});
		let frames;
		cy.on("window:before:load", (win) => {
			win.localStorage.removeItem("_doctype:" + ARTICLE);
			frames = watchReaderFrames(win, name);
		});
		openArticle("public");
		cy.then(() => expectFrames(frames));
		cy.reload();
		cy.then(() => expectFrames(frames));
		dismissKanbanNotices();

		cy.window().then((win) => { win.frappe.new_doc(ARTICLE); });
		cy.get('.page-container:visible [data-fieldname="headline"] input:visible').should("be.enabled");
		cy.get(readerMode).should("not.exist");
		cy.get(".page-container:visible > .page-head .title-text").should("be.visible");
		cy.window().then((win) => {
			frames.reader = 0;
			frames.incomplete = 0;
			win.frappe.set_route("Form", ARTICLE, name);
		});
		cy.then(() => expectFrames(frames));
	});

	it("opens a formatted article from the news list and Desk search in both themes and languages", () => {
		cy.viewport(1440, 960);
		login("reader");
		const { name, headline } = fixture.articles.public;
		openDesk(`/app/corporate-news?name=${encodeURIComponent(name)}`);
		let frames;
		cy.window().then((win) => { frames = watchReaderFrames(win, name); });
		cy.contains(".list-row-container a:visible", headline).click();
		cy.location("pathname").should("eq", articleRoute(name));
		cy.get(`${readerMode} .title-text`).should("have.text", headline);
		cy.get(articleBody).find("a").should("have.attr", "href", "/app").and("have.text", "Desk");
		cy.get(`${readerMode} [data-fieldname="company"]`).should("not.be.visible");
		cy.get(`${readerMode} .form-sidebar:visible`).should("not.exist");
		cy.get(`${readerMode} .dinext-news-date`).should("contain.text", "Published");
		cy.contains(`${readerMode} button`, "Rate publication").should("be.visible");
		cy.then(() => expectReaderFrames(frames));

		for (const theme of ["dark", "light"]) {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.document().its("documentElement").should("have.attr", "data-theme", theme);
			cy.get(articleBody).should("be.visible");
			cy.get(deskNavigation).should("be.visible");
		}

		cy.get(workspaceRail).trigger("mouseover", { eventConstructor: "MouseEvent" });
		cy.get("body").should("have.class", "dinext-ws-sidebar-hover-open");
		cy.get(`${deskNavigation} .item-anchor[href="/app/dinext"]:visible`).click({ scrollBehavior: false });
		cy.location("pathname").should("eq", "/app/dinext");
		cy.get('.page-container[data-page-route="Workspaces"]:visible').should("exist");

		const query = headline.split(" ").at(-1);
		cy.intercept("POST", "**/api/method/frappe.utils.global_search.search").as("articleSearch");
		cy.get("#navbar-search").clear().type(query);
		cy.contains(".awesomplete li:visible", `Search for ${query}`).click({ scrollBehavior: false });
		cy.wait("@articleSearch").its("response.statusCode").should("eq", 200);
		// Global Search uses the Form route by default and the canonical route with Fuzzy Search.
		const formRoute = `/app/Form/${encodeURIComponent(ARTICLE)}/${encodeURIComponent(name)}`;
		cy.get(".search-dialog:visible .result-section-link")
			.filter(`[href="${articleRoute(name)}"], [href="${formRoute}"]`).should("have.length", 1).click();
		cy.location("pathname").should("eq", articleRoute(name));
		cy.get(`${readerMode} .title-text`).should("have.text", headline);

		cy.viewport(390, 844);
		login("ru");
		openArticle("public");
		cy.get(".navbar-home").should("be.visible");
		cy.get(`${workspaceRail}:visible`).should("not.exist");
		cy.document().should((doc) => {
			const viewport = doc.documentElement;
			expect(viewport.scrollWidth).to.be.at.most(viewport.clientWidth + 1);
		});
		cy.get(`${readerMode} .dinext-news-date`).should("contain.text", "Опубликовано");
		cy.contains(`${readerMode} button`, "Оценить").should("be.visible");
		cy.get(`${readerMode} .comment-box`).should("be.visible");
		cy.get(`${readerMode} .comment-box .btn-comment`).should(([$button]) => {
			expect($button.getBoundingClientRect().right).to.be.at.most($button.ownerDocument.defaultView.innerWidth);
		});
		cy.get(articleBody).should(([$body]) => {
			expect($body.getBoundingClientRect().right).to.be.at.most($body.ownerDocument.defaultView.innerWidth);
		});
	});

	it("shows allowed comments and threaded replies immediately below the article", () => {
		login("reader");
		const article = openArticle("public");
		const visible = "Где посмотреть расписание доступных комнат?";
		const privateNote = "Позвонить секретарю до конца дня";
		const mentionText = "Просьба проверить доступность комнат";
		const reply = "Расписание открывается в карточке бронирования";
		const timeline = `${readerMode} .timeline-items`;
		comment(visible);
		cy.contains(timeline, visible).should("be.visible");
		comment(privateNote, "Visible to only you");
		cy.contains(timeline, privateNote).should("be.visible");
		cy.call("frappe.desk.form.utils.add_comment", {
			reference_doctype: ARTICLE, reference_name: article.name,
			content: `<p><span class="mention" data-id="${fixture.users.other}">@Михаил</span> ${mentionText}</p>`,
			comment_email: fixture.users.reader, comment_by: "Анна Савина",
			custom_visibility: "Visible to mentioned",
		});

		login("other");
		// Open on a phone before Comment Xt focuses and scrolls its rich text editor.
		cy.viewport(390, 844);
		openArticle("public");
		cy.contains(timeline, privateNote).should("not.exist");
		cy.contains(timeline, mentionText).should("be.visible");
		cy.contains(`${timeline} .timeline-item[data-doctype="Comment"]`, visible)
			.find(".reply-btn").click();
		cy.get(`${timeline} .reply-container [contenteditable="true"]:visible`).should("be.visible").type(reply);
		cy.get(`${timeline} .reply-container .submit-reply:visible`).click();
		cy.contains(`${timeline} .threaded-reply-container`, reply).should("be.visible");
		for (const width of [390, 600, 601, 1280]) {
			cy.viewport(width, 844);
			cy.get(`${timeline} .reply-wrapper:visible, ${readerMode} .comment-select-group:visible`)
				.should(($controls) => {
					expect($controls.filter(".reply-wrapper").length).to.be.greaterThan(0);
					for (const item of $controls) {
						const rect = item.getBoundingClientRect();
						expect(rect.left).to.be.at.least(-1);
						expect(rect.right).to.be.at.most(width + 1);
						expect(item.scrollWidth).to.be.at.most(item.clientWidth + 1);
					}
				});
		}

		login("ru");
		openArticle("public");
		cy.contains(`${timeline} .threaded-reply-container`, reply).should("be.visible");
		cy.contains(timeline, privateNote).should("not.exist");
		cy.contains(timeline, mentionText).should("not.exist");
		cy.get(`${timeline} > .timeline-item:not([data-doctype="Comment"])`).filter(":visible").should("not.exist");
	});

	it("preserves one editable rating per reader and hides only the private feedback", () => {
		login("reader");
		openArticle("public");
		let publicRating;
		let privateRating;
		selectRating("Расписание легко открыть", 4, { audience: "Everyone who can read" })
			.then((name) => { publicRating = name; });
		cy.location("pathname").should("eq", articleRoute(fixture.articles.public.name));
		selectRating("Ссылку на расписание проверила", 5, { edit: true, keyboard: true })
			.then((name) => expect(name).to.eq(publicRating));
		cy.window().then((win) => {
			cy.get(`${feedbackPanel} .dinext-news-review-average`).should("contain.text", win.format_number(5, null, 1));
		});
		openArticle("private");
		selectRating("Нужен контакт дежурного", 3, { audience: "category owner" })
			.then((name) => { privateRating = name; });

		login("other");
		cy.then(() => {
			cy.request(resource(RATING, publicRating)).its("body.data.feedback")
				.should("eq", "Ссылку на расписание проверила");
			cy.request({ url: resource(RATING, privateRating), failOnStatusCode: false }).its("status").should("eq", 403);
		});
		openArticle("public");
		cy.contains(`${feedbackPanel} .dinext-news-review`, "Ссылку на расписание проверила").should("be.visible");
		openArticle("private");
		cy.get(`${feedbackPanel} .dinext-news-review-summary`).should("contain.text", "No visible ratings yet");
		cy.get(`${feedbackPanel} .dinext-news-review`).should("not.exist");
		selectRating("Добавьте часы приёма заявок", 4).then((name) => {
			expect(name).not.to.eq(privateRating);
			cy.request(resource(RATING, name)).its("body.data.feedback").should("eq", "Добавьте часы приёма заявок");
		});

		login("owner");
		openArticle("private");
		cy.contains(`${feedbackPanel} .dinext-news-review`, "Нужен контакт дежурного").should("be.visible");
		cy.then(() => {
			cy.request(resource(RATING, privateRating)).its("body.data.feedback").should("eq", "Нужен контакт дежурного");
		});
	});

	it("keeps the review text after a rejected save", () => {
		login("reader");
		openArticle("public");
		cy.contains(`${feedbackPanel} button`, /^(Rate publication|Edit review)$/).click();
		waitForReview();
		cy.get(`${reviewDialog} [role="slider"]`).focus().trigger("keydown", {
			key: "End", eventConstructor: "KeyboardEvent",
		});
		const field = `${reviewDialog} [data-fieldname="feedback"] textarea:visible`;
		const text = "Проверка времени регистрации завершена.";
		cy.get(field).should("be.enabled").type(`{selectall}${text}`, { delay: 0 });
		cy.intercept("POST", /\/api\/method\/frappe\.client\.(insert|set_value)$/, {
			statusCode: 403,
			body: { exc_type: "PermissionError" },
		}).as("rejectReview");
		cy.contains(`${reviewDialog} .modal-footer .btn-primary`, "Save").click();
		cy.wait("@rejectReview").its("response.statusCode").should("eq", 403);
		cy.get(field).should("have.value", text);
		cy.get(`${reviewDialog} .modal-footer .btn-primary`).should("be.enabled");
	});

	it("updates and withdraws an urgent article in an open mobile Desk session", () => {
		cy.viewport(390, 844);
		login("reader");
		openArticle("public");
		const { name, headline } = fixture.articles.urgent;
		const href = articleRoute(name);
		cy.get(releaseBanner).should("exist").and("not.be.visible");
		cy.window().its("frappe.realtime.socket.connected").should("eq", true);
		cy.window().then((win) => { win.dinextNewsOpenTab = true; });
		cy.task("corporateNewsPublishUrgent", null, { timeout: 180000 });
		cy.get(releaseBanner).should("have.css", "background-color", "rgb(41, 59, 83)");
		let frames;
		cy.window().then((win) => { frames = watchReaderFrames(win, name); });
		cy.contains(`${releaseBanner} a`, headline).should("be.visible").and("have.attr", "href", href).click();
		cy.location("pathname").should("eq", href);
		cy.get(articleBody).should("be.visible");
		cy.then(() => expectReaderFrames(frames));
		cy.get(".notifications-icon:visible").first().click();
		cy.contains(".notification-item:visible", headline).should("have.attr", "href", href).click();
		cy.task("corporateNewsWithdrawUrgent", null, { timeout: 180000 });
		cy.get(releaseBanner).should("not.be.visible");
		cy.window().its("dinextNewsOpenTab").should("eq", true);
		cy.request({ url: resource(ARTICLE, name), failOnStatusCode: false }).its("status").should("eq", 403);
	});

	it("keeps the active urgent color readable and restores the theme background", () => {
		login("reader");
		let announcement = {
			headline: "Urgent Desk announcement",
			route: articleRoute(fixture.articles.public.name),
			version: "theme",
		};
		cy.intercept("GET", announcementMethod, (request) => {
			request.reply({ message: announcement });
		});
		const changeAnnouncement = (version, color) => {
			cy.window().then((win) => {
				announcement = { ...announcement, headline: version, version, background_color: color };
				win.dispatchEvent(new win.Event("online"));
			});
			cy.contains(`${releaseBanner} a`, version).should("be.visible");
		};
		const expectTint = (background, foreground) => {
			cy.get(releaseBanner).should("have.css", "background-color", background);
			cy.get(`${releaseBanner} a`).should("have.css", "color", foreground);
			cy.get(`${releaseBanner} button`).should("have.css", "color", foreground);
		};
		openArticle("public");
		cy.window().then((win) => win.frappe.ui.set_theme("light"));
		cy.document().its("documentElement").should("have.attr", "data-theme", "light");
		cy.get(releaseBanner).should("be.visible").invoke("css", "background-color").then((themeColor) => {
			changeAnnouncement("Dark announcement", "#293B53");
			expectTint("rgb(41, 59, 83)", "rgb(255, 255, 255)");
			cy.window().then((win) => win.frappe.ui.set_theme("dark"));
			cy.document().its("documentElement").should("have.attr", "data-theme", "dark");
			changeAnnouncement("Light announcement", "#FFF4B8");
			expectTint("rgb(255, 244, 184)", "rgb(0, 0, 0)");
			changeAnnouncement("Announcement without a color");
			cy.get(releaseBanner).should("not.have.css", "background-color", "rgb(255, 244, 184)");
			cy.window().then((win) => win.frappe.ui.set_theme("light"));
			cy.get(releaseBanner).should("have.css", "background-color", themeColor);
			cy.get(`${releaseBanner} button`).click();
			cy.get(releaseBanner).should("not.be.visible");
		});
	});
});
