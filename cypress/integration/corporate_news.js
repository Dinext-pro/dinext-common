const ARTICLE = "Corporate News";
const RATING = "Publication Rating";
const readerMode = ".page-container.dinext-news-reader:visible";
const articleBody = `${readerMode} [data-fieldname="article"] .control-value:visible`;
const workspaceRail = `${readerMode} .dinext-ws-rail-section`;
const deskNavigation = `${workspaceRail} .desk-sidebar`;
const actionsMenu = ".page-head:visible .actions-btn-group";
const releaseBanner = "[data-dinext-live-announcement]";
const resource = (type, name) => `/api/resource/${encodeURIComponent(type)}/${encodeURIComponent(name)}`;
const articleRoute = (name) => `/app/corporate-news/${encodeURIComponent(name)}`;

describe("Corporate News in Desk", () => {
	let fixture;

	before(() => {
		cy.task("corporateNewsSeed", null, { timeout: 180000, log: false }).then((data) => { fixture = data; });
	});

	after(() => cy.task("corporateNewsCleanup", null, { timeout: 180000 }));

	function login(user) {
		cy.login(fixture.users[user], fixture.password);
	}

	function openDesk(path) {
		cy.visit(path);
		cy.window().its("frappe.csrf_token").should("be.a", "string").and("not.eq", "None");
		cy.window().its("frappe.session.user").should("not.eq", "Guest");
		cy.window().then((win) => {
			const dismissKanbanNotice = () => {
				const dialog = win.frappe.msg_dialog;
				if (dialog?.$wrapper?.is(":visible") && /Kanban Board|Доска Канбан|Канбан-доска/i.test(dialog.msg_area?.text())) {
					dialog.hide();
				}
			};
			win.$(win.document).off("shown.bs.modal.corporateNews")
				.on("shown.bs.modal.corporateNews", dismissKanbanNotice);
			dismissKanbanNotice();
		});
	}

	function openArticle(key) {
		const article = fixture.articles[key];
		openDesk(articleRoute(article.name));
		cy.window().its("cur_frm.doc.name").should("eq", article.name);
		return article;
	}

	function chooseAction(kind) {
		const action = fixture.transitions[kind].action;
		cy.scrollTo("top", { ensureScrollable: false });
		cy.get(`${actionsMenu} > button:visible`).click({ scrollBehavior: false });
		cy.window().then((win) => {
			cy.contains(`${actionsMenu} .dropdown-item:visible`, win.__(action)).click({ scrollBehavior: false });
		});
	}

	function expectTransition(kind) {
		cy.window().its("cur_frm.doc.workflow_state").should("eq", fixture.transitions[kind].state);
	}

	function comment(text, visibility = "Visible to everyone") {
		const box = `${readerMode} .comment-box`;
		cy.get(`${box} select[name="visibility"]`).select(visibility);
		cy.get(`${box} [contenteditable="true"]:visible`).click().type(text);
		cy.get(`${box} .btn-comment:visible`).click();
	}

	function selectRating(text, stars) {
		cy.intercept("POST", "**/api/method/frappe.desk.form.save.savedocs").as("saveRating");
		cy.contains(`${readerMode} .dinext-news-feedback button`, "Rate").click();
		cy.window().its("cur_frm.doc.doctype").should("eq", RATING);
		cy.get(`.page-container:visible [data-fieldname="score"] svg[data-rating="${stars}"]:visible`).click("right");
		cy.get('.page-container:visible [data-fieldname="feedback"] textarea:visible').clear().type(text);
		cy.contains(".page-head .primary-action:visible", "Save").click();
		cy.wait("@saveRating").then(({ response }) => {
			expect(response.statusCode, response.body?.exception || "Rating saved").to.eq(200);
		});
		return cy.window().should((win) => {
			expect(Boolean(win.cur_frm.is_new())).to.eq(false);
			expect(win.cur_frm.doc.__unsaved).not.to.eq(1);
		}).then((win) => win.cur_frm.doc.name);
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

	it("opens a formatted article from the news list and Desk search in both themes and languages", () => {
		cy.viewport(1440, 960);
		login("reader");
		const { name, headline } = fixture.articles.public;
		const newsList = `/app/corporate-news?name=${encodeURIComponent(name)}`;
		openDesk(newsList);
		cy.contains(".list-row-container a:visible", headline).click();
		cy.location("pathname").should("eq", articleRoute(name));
		cy.get(`${readerMode} .title-text`).should("have.text", headline);
		cy.get(articleBody).find("a").should("have.attr", "href", "/app").and("have.text", "Desk");
		cy.get(`${readerMode} [data-fieldname="company"]`).should("not.be.visible");
		cy.get(`${readerMode} .form-sidebar:visible`).should("not.exist");
		cy.get(`${readerMode} .dinext-news-date`).should("contain.text", "Published");
		cy.contains(`${readerMode} button`, "Rate").should("be.visible");

		for (const theme of ["dark", "light"]) {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.document().its("documentElement").should("have.attr", "data-theme", theme);
			cy.get(articleBody).should("be.visible");
			cy.get(deskNavigation).should("be.visible");
		}
		openDesk(newsList);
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

		// The standard search dialog can stay open after the route changes.
		cy.get("body").then(($body) => {
			const close = $body.find(".search-dialog.show .btn-modal-close:visible");
			if (close.length) cy.wrap(close).click({ scrollBehavior: false });
		});
		cy.get(".search-dialog:visible").should("not.exist");

		cy.get(workspaceRail).trigger("mouseover", { eventConstructor: "MouseEvent" });
		cy.get("body").should("have.class", "dinext-ws-sidebar-hover-open");
		cy.get(`${deskNavigation} .item-anchor[href="/app/dinext"]:visible`).click({ scrollBehavior: false });
		cy.location("pathname").should("eq", "/app/dinext");
		cy.get('.page-container[data-page-route="Workspaces"]:visible').should("exist");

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
		openArticle("public");
		cy.contains(timeline, privateNote).should("not.exist");
		cy.contains(timeline, mentionText).should("be.visible");
		cy.contains(`${timeline} .timeline-item[data-doctype="Comment"]`, visible)
			.find(".reply-btn").click();
		cy.get(`${timeline} .reply-container [contenteditable="true"]:visible`).click().type(reply);
		cy.get(`${timeline} .reply-container .submit-reply:visible`).click();
		cy.contains(`${timeline} .threaded-reply-container`, reply).should("be.visible");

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
		selectRating("Расписание легко открыть", 4).then((name) => { publicRating = name; });
		cy.get('.page-container:visible [data-fieldname="score"]').should("contain.text", "Everyone who can read");
		openArticle("public");
		selectRating("Ссылку на расписание проверила", 5).then((name) => expect(name).to.eq(publicRating));
		openArticle("private");
		selectRating("Нужен контакт дежурного", 3).then((name) => { privateRating = name; });
		cy.get('.page-container:visible [data-fieldname="score"]').should("contain.text", "category owner");

		login("other");
		cy.then(() => {
			cy.request(resource(RATING, publicRating)).its("body.data.feedback")
				.should("eq", "Ссылку на расписание проверила");
			cy.request({ url: resource(RATING, privateRating), failOnStatusCode: false }).its("status").should("eq", 403);
		});
		openArticle("private");
		cy.contains(`${readerMode} button`, "View Ratings").click();
		cy.window().its("cur_list.doctype").should("eq", RATING);
		cy.get(".page-container:visible .no-result").should("be.visible");
		openArticle("private");
		selectRating("Добавьте часы приёма заявок", 4).then((name) => {
			expect(name).not.to.eq(privateRating);
			cy.request(resource(RATING, name)).its("body.data.feedback").should("eq", "Добавьте часы приёма заявок");
		});

		login("owner");
		cy.then(() => {
			cy.request(resource(RATING, privateRating)).its("body.data.feedback").should("eq", "Нужен контакт дежурного");
		});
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
		cy.contains(`${releaseBanner} a`, headline).should("be.visible").and("have.attr", "href", href).click();
		cy.location("pathname").should("eq", href);
		cy.get(articleBody).should("be.visible");
		cy.get(".notifications-icon:visible").first().click();
		cy.contains(".notification-item:visible", headline).should("have.attr", "href", href).click();
		cy.task("corporateNewsWithdrawUrgent", null, { timeout: 180000 });
		cy.get(releaseBanner).should("not.be.visible");
		cy.window().its("dinextNewsOpenTab").should("eq", true);
		cy.request({ url: resource(ARTICLE, name), failOnStatusCode: false }).its("status").should("eq", 403);
	});
});
