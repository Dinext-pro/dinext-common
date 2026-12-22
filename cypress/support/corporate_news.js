const readerMode = ".page-container.dinext-news-reader:visible";
const articleBody = `${readerMode} [data-fieldname="article"] .control-value:visible`;
const actionsMenu = ".page-head:visible .actions-btn-group";
const feedbackPanel = `${readerMode} .dinext-news-feedback`;
const articleRoute = (name) => `/app/corporate-news/${encodeURIComponent(name)}`;

export { readerMode, articleBody, articleRoute, actionsMenu, feedbackPanel };

export function corporateNewsSite() {
	const fixture = {};

	before(() => {
		cy.task("corporateNewsSeed", null, { timeout: 180000, log: false }).then((data) => { Object.assign(fixture, data); });
	});

	after(() => cy.task("corporateNewsCleanup", null, { timeout: 180000 }));

	function login(user) {
		cy.login(fixture.users[user], fixture.password);
	}

	function dismissKanbanNotices() {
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

	function openDesk(path) {
		cy.visit(path, { retryOnStatusCodeFailure: true });
		cy.window().its("frappe.csrf_token").should("be.a", "string").and("not.eq", "None");
		cy.window().its("frappe.session.user").should("not.eq", "Guest");
		dismissKanbanNotices();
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

	return { fixture, login, openDesk, openArticle, chooseAction, expectTransition, dismissKanbanNotices };
}
