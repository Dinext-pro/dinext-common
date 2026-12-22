export function dismissKanbanNotices() {
	cy.window().then((win) => {
		const dismissKanbanNotice = () => {
			const dialog = win.frappe.msg_dialog;
			if (dialog?.$wrapper?.is(":visible") && /Kanban Board|Доска Канбан|Канбан-доска/i.test(dialog.msg_area?.text())) {
				dialog.hide();
			}
		};
		win.$(win.document).off("shown.bs.modal.dinextFixture")
			.on("shown.bs.modal.dinextFixture", dismissKanbanNotice);
		dismissKanbanNotice();
	});
}
