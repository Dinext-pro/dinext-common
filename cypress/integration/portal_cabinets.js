const api = "dinext_common.dinext_dashboard.api.";
const widget = (id) => `[data-portal-widget="${id}"]`;
const cabinetGrid = ".dinext-dashboard .dinext-workspace-hub > .dx-grid";

describe("Dinext Portal cabinets", () => {
	let fixture;

	before(() => cy.task("portalCabinetSeed", null, { log: false }).then((result) => { fixture = result; }));
	after(() => { if (fixture) cy.task("portalCabinetCleanup", fixture.key); });

	function as(role, workspace) {
		const user = fixture[role];
		cy.login(user, fixture.password);
		cy.openDesk(encodeURI(workspace));
	}

	function dashboard(workspace) {
		return cy.call(api + "get_dashboard", { workspace }).its("body.message");
	}

	it("opens both cabinets by their Desk routes with independent widgets", () => {
		as("employee", "/app/мой-кабинет");
		cy.get(widget("cabinet-profile")).should("contain.text", "Елена Морозова")
			.find(".portal-employee-avatar img").should("be.visible");
		cy.get(widget("cabinet-earnings")).should("be.visible");
		cy.get(widget("cabinet-profile")).find("strong a").should("have.attr", "href").and("include", "/app/employee/");
		cy.get(widget("cabinet-profile")).should(($row) => {
			expect(parseFloat(getComputedStyle($row[0]).columnGap)).to.be.greaterThan(0);
		});
		as("lead", "/app/моя-команда");
		cy.get(widget("team-profile")).should("contain.text", "Антон Волков")
			.find(".portal-employee-avatar img").should("be.visible");
		cy.contains(widget("team-approvals") + " .portal-employee-label", "Елена Морозова")
			.find(".portal-employee-avatar img").should("be.visible");
		cy.get(widget("team-feedback")).should(($card) => {
			$card[0].scrollIntoView({ block: "center", behavior: "instant" });
			expect($card).to.be.visible;
		});
		cy.get('[data-widget-id="team-plan"]').should("not.exist");
	});

	it("places absence approvals on the team dashboard by default", () => {
		as("employee", "/app/my-cabinet");
		cy.get(widget("cabinet-profile")).should("be.visible");
		cy.get(widget("cabinet-approvals")).should("not.exist");

		as("lead", "/app/my-team");
		cy.get(widget("team-approvals")).find("h3").should("have.text", "Согласование отсутствий");
		cy.get(widget("team-approvals")).should("contain.text", "Елена Морозова");
	});

	it("shows team members and their leave in one overview with the four-week calendar below", () => {
		as("lead", "/app/my-team");
		cy.get(widget("team-approvals")).should("contain.text", "Елена Морозова");
		const overview = widget("team-directory");
		cy.get(widget("team-today")).should("not.exist");
		cy.get(overview).find("h3").should("have.text", "Команда сегодня");
		cy.get(overview).should("contain.text", "В команде").and("contain.text", "В отпуске");
		cy.get(overview).find(".portal-employee-avatar").should("have.length", 2);
		cy.contains(overview + " .dx-roster .dx-entry", "Елена Морозова").within(() => {
			cy.get(".portal-employee-avatar").should("have.length", 1);
			cy.get("button.dx-meta").should("have.length", 2);
		});
		cy.get(overview).contains("a", "Оргструктура").should("have.attr", "href", "/app/dinext-org-chart");
		cy.get(widget("team-leave")).find('[data-portal-range="weeks"]').should("exist");
		cy.get(widget("team-leave")).contains("button", "Год").click();
		cy.get(widget("team-leave")).find('[data-portal-range="year"]').should("exist");
	});

	it("opens a leave record from the team member's displayed dates", () => {
		as("lead", "/app/my-team");
		cy.contains(widget("team-directory") + " .dx-entry", "Елена Морозова")
			.find("button.dx-meta").first().click();
		cy.location("pathname").should("include", "/app/leave-application/");
		cy.window().its("cur_frm.doc.name").should("eq", `Северная Линия ${fixture.key} Отпуск 0`);
	});

	it("shows the team overview next to both decision queues in the first row", () => {
		cy.viewport(1440, 960);
		as("lead", "/app/my-team");
		cy.get(widget("team-leave")).find("canvas").should("exist");
		cy.get(cabinetGrid).should(($grid) => {
			const bounds = (id) => $grid.find(widget(id))[0].getBoundingClientRect();
			const team = bounds("team-directory");
			const queue = bounds("team-approvals");
			const feedback = bounds("team-feedback");
			const leave = bounds("team-leave");
			expect(team.top).to.be.closeTo(queue.top, 1);
			expect(team.right).to.be.lessThan(queue.left);
			expect(queue.left).to.be.closeTo(feedback.left, 1);
			expect(feedback.top).to.be.greaterThan(queue.bottom);
			expect($grid.find(widget("team-leave")).closest(".grid-stack-item")[0].clientWidth)
				.to.be.closeTo($grid[0].clientWidth, 1);
			expect(leave.top).to.be.greaterThan(team.bottom);
		});
	});

	it("aligns the personal calendar and requests below the profile and actions", () => {
		cy.viewport(1440, 960);
		as("employee", "/app/my-cabinet");
		cy.get('[data-widget-id="cabinet-events"] a time').should("exist");
		cy.get('[data-widget-id="cabinet-leave"]').scrollIntoView().should("be.visible");
		cy.get(cabinetGrid).should(($grid) => {
			const calendar = $grid.find('[data-widget-id="cabinet-events"] .portal-cabinet-panel')[0];
			const requests = $grid.find(widget("cabinet-requests"))[0];
			const leave = $grid.find('[data-widget-id="cabinet-leave"]')[0];
			const profile = $grid.find(widget("cabinet-profile"))[0];
			const left = calendar.getBoundingClientRect();
			const right = requests.getBoundingClientRect();
			expect(left.top).to.be.greaterThan(profile.getBoundingClientRect().bottom);
			expect(left.top).to.be.greaterThan(leave.getBoundingClientRect().bottom);
			expect(left.right).to.be.lessThan(right.left);
			expect(left.top).to.be.greaterThan(right.top);
			expect(getComputedStyle(calendar).borderRadius).to.equal(getComputedStyle(requests).borderRadius);
			expect(getComputedStyle(calendar.querySelector("h3")).fontSize)
				.to.equal(getComputedStyle(requests.querySelector("h3")).fontSize);
		});
	});

	it("stacks cabinet panels without clipping actions on a phone in both themes", () => {
		for (const [role, route, last] of [
			["employee", "my-cabinet", "cabinet-earnings"],
			["lead", "my-team", "team-leave"],
		]) {
			as(role, "/app/" + route);
			cy.get(widget(last)).should("exist");
			for (const [width, theme] of [[320, "light"], [360, "dark"]]) {
				cy.viewport(width, 800);
				cy.document().then((doc) => doc.documentElement.setAttribute("data-theme", theme));
				cy.get(cabinetGrid).should(($grid) => {
					const grid = $grid[0];
					expect(grid.querySelector("[aria-busy=true]")).to.be.null;
					expect(grid.scrollWidth).to.be.at.most(grid.clientWidth + 1);
					const gap = parseFloat(getComputedStyle(grid).rowGap);
					const cards = [...grid.querySelectorAll(":scope > .grid-stack-item > .grid-stack-item-content")]
						.map((el) => el.getBoundingClientRect())
						.filter((rect) => rect.height)
						.sort((a, b) => a.top - b.top);
					expect(cards.length).to.be.greaterThan(2);
					for (const [index, card] of cards.entries()) {
						expect(card.width, "mobile card width").to.be.closeTo(grid.clientWidth, 1);
						if (index) expect(card.top - cards[index - 1].bottom, "mobile card gap").to.be.closeTo(gap, 1);
					}
					for (const action of grid.querySelectorAll(".portal-cabinet-action, .shortcut-widget-box")) {
						expect(action.scrollWidth).to.be.at.most(action.clientWidth + 1);
					}
					const earnings = grid.querySelector('[data-kind="portal_earnings"] .chart-container svg');
					if (earnings) {
						expect(earnings.clientWidth).to.be.at.most(earnings.parentElement.clientWidth + 1);
					}
					const panels = [...grid.querySelectorAll(".portal-cabinet-panel")]
						.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
					expect(panels.length).to.be.greaterThan(2);
					let bottom = grid.querySelector(".portal-cabinet-profile").getBoundingClientRect().bottom;
					for (const panel of panels) {
						const bounds = panel.getBoundingClientRect();
						expect(panel.closest(".grid-stack-item").clientWidth).to.be.closeTo(grid.clientWidth, 1);
						expect(bounds.top).to.be.greaterThan(bottom);
						expect(panel.scrollHeight).to.be.at.most(panel.clientHeight + 2);
						bottom = bounds.bottom;
					}
				});
				cy.get(`${cabinetGrid} .portal-cabinet-links .btn`).last().scrollIntoView().should("be.visible");
			}
			// Initialising in phone mode must not cache the mobile gap for the desktop grid.
			cy.reload();
			cy.get(widget(last)).should("exist");
			cy.viewport(1440, 960);
			cy.get(cabinetGrid).should(([grid]) => {
				const content = grid.querySelector(":scope > .grid-stack-item > .grid-stack-item-content");
				const style = getComputedStyle(content);
				const inset = parseFloat(style.top) + parseFloat(style.bottom);
				expect(inset, "desktop gap after mobile load").to.be.closeTo(parseFloat(getComputedStyle(grid).columnGap), 1);
			});
		}
	});

	it("renders compact portal panels without horizontal overflow in both themes", () => {
		for (const [role, route, id] of [
			["employee", "my-cabinet", "cabinet-earnings"],
			["lead", "my-team", "team-leave"],
		]) {
			as(role, "/app/" + route);
			cy.viewport(1440, 960);
			cy.get(widget(id)).should("have.class", "portal-cabinet-panel");
			cy.get(widget(id)).find("h3").scrollIntoView({ offset: { top: -120, left: 0 } }).should("be.visible");
			cy.viewport(390, 844);
			for (const theme of ["light", "dark"]) {
				cy.document().then((doc) => doc.documentElement.setAttribute("data-theme", theme));
				cy.get(widget(id)).should(($card) => {
					expect($card[0].scrollWidth).to.be.at.most($card[0].clientWidth + 2);
				});
			}
		}
	});

	it("renders signed energy changes and a profile link without changing the site policy", () => {
		as("employee", "/app/my-cabinet");
		cy.get(widget("cabinet-profile")).should("exist");
		cy.window().then(async (win) => {
			const panel = win.document.createElement("div");
			win.document.body.append(panel);
			const view = win.dinext_common.dashboard.renderers.get("portal_energy").mount(panel, {
				id: "test-energy", title: "Energy Points", options: "{}",
			});
			try {
				await view.refresh({ balance: 87, month: -3, series: [90, -3],
					link: { label: "Points History", parts: ["user-profile", fixture.employee] } });
				expect(panel.textContent).to.include("87").and.to.include("-3").and.to.include("Points History");
				expect(panel.querySelectorAll(".dx-spark span")).to.have.length(2);
				expect(panel.querySelector(".dx-spark .debit")).to.exist;
			} finally {
				view.destroy();
				panel.remove();
			}
		});
	});

	it("formats zero and fractional balances without HTML", () => {
		as("employee", "/app/my-cabinet");
		cy.get(widget("cabinet-balance")).should("be.visible");
		cy.window().then((win) => {
			const handler = win.dinext_common.dashboard.renderers.get("portal_balance");
			const panel = win.document.createElement("section");
			const view = handler.mount(panel, { id: "balance-fixture", title: "Остаток", options: "{}" });
			win.document.body.append(panel);
			const originalLanguage = win.frappe.boot.lang;
			win.frappe.boot.lang = "ru";
			return Promise.resolve(view.refresh({ year: 2027, balances: [
				{ days: 2.5, label: "Оплачиваемый отпуск" }, { days: 0, label: "Учебный отпуск" },
				{ days: null, label: "Нет данных" },
			] })).then(() => {
				const metrics = Array.from(panel.querySelectorAll(".portal-cabinet-metric"));
				expect(metrics.map(node => node.textContent.replace(/\s+/g, " "))).to.deep.equal(["2,5 дн.", "0 дн.", "—"]);
				expect(metrics.every(node => !node.children.length)).to.equal(true);
				expect(panel.querySelectorAll("button[aria-label] svg")).to.have.length(2);
			}).finally(() => { win.frappe.boot.lang = originalLanguage; view.destroy(); panel.remove(); });
		});
	});

	it("loads only personal earnings and Helpdesk records", () => {
		cy.viewport(320, 844);
		as("employee", "/app/my-cabinet");
		dashboard("My Cabinet").then(({ widgets }) => {
			const amounts = widgets.find((row) => row.id === "cabinet-earnings").data.currencies[0].amounts;
			expect(amounts.reduce((sum, value) => sum + value, 0)).to.equal(120000);
			const requests = widgets.find((row) => row.id === "cabinet-requests").data;
			if (fixture.tickets.length) {
				expect(requests.items.map((item) => item.name)).to.have.members(fixture.tickets.map((item) => item.name));
			} else {
				expect(requests.unavailable).to.equal("helpdesk");
			}
		});
		cy.get(widget("cabinet-earnings")).find(".x.axis text").should(($labels) => {
			expect(Array.from($labels, (node) => node.textContent.trim())).to.deep.equal(["Q1", "Q2", "Q3", "Q4"]);
		});
	});

	it("opens the corresponding Event when its date is clicked in My Calendar", () => {
		as("employee", "/app/my-cabinet");
		const route = "/app/event/" + encodeURIComponent(fixture.event);
		cy.contains('[data-widget-id="cabinet-events"] a', "Встреча по кадровому порталу")
			.should("have.attr", "href", route);
		cy.contains('[data-widget-id="cabinet-events"] a', "Встреча по кадровому порталу").find("time").click();
		cy.location("pathname").should("eq", route);
		cy.window().its("cur_frm.doc.name").should("eq", fixture.event);
	});

	it("opens readable Event details when the native form route is unavailable", () => {
		as("employee", "/app/my-cabinet");
		dashboard("My Cabinet").then(({ widgets }) => {
			const { data, title } = widgets.find((row) => row.id === "cabinet-events");
			cy.get('[data-widget-id="cabinet-events"].dx-loaded').then(($host) => {
				const host = $host[0];
				const win = host.ownerDocument.defaultView;
				const rendered = win.document.createElement("div");
				rendered.id = "calendar-without-event-route";
				host.replaceChildren(rendered);
				const availability = cy.stub(win.frappe.model, "can_read");
				availability.withArgs("Event").returns(false);
				try {
					const renderer = win.dinext_common.dashboard.renderers.get("portal_my_events");
					renderer.mount(rendered, { title }).refresh(data);
				} finally {
					availability.restore();
				}
			});
		});
		cy.intercept({
			method: "GET",
			pathname: "/api/method/frappe.client.get",
			query: { doctype: "Event", name: fixture.event },
		}).as("calendarEvent");
		cy.get("#calendar-without-event-route button time").first().click();
		cy.wait("@calendarEvent").its("response.statusCode").should("eq", 200);
		cy.get(".modal.show").should("contain.text", "Встреча по кадровому порталу")
			.and("contain.text", "Обсуждение кадрового портала");
	});

	it("uses Helpdesk colors for status counts and ticket rows in both themes", () => {
		if (!fixture.tickets.length) return;
		as("employee", "/app/my-cabinet");
		for (const theme of ["light", "dark"]) {
			cy.document().then((doc) => doc.documentElement.setAttribute("data-theme", theme));
			cy.get(widget("cabinet-requests")).should(($card) => {
				const card = $card[0];
				const fill = (badge) => getComputedStyle(badge).backgroundColor;
				const fills = fixture.tickets.map(({ subject, status, color }) => {
					const selector = ".indicator-pill." + color.toLowerCase();
					const count = card.querySelector(".dx-entry " + selector);
					const badge = card.querySelector("li " + selector);
					expect(count.textContent).to.equal(status + " · 1");
					expect(badge.textContent).to.equal(status);
					expect(badge.closest("li").textContent).to.include(subject);
					expect(fill(badge)).to.equal(fill(count)).and.not.equal("rgba(0, 0, 0, 0)");
					return fill(badge);
				});
				expect(new Set(fills).size).to.equal(fixture.tickets.length);
			});
		}
	});

	it("saves request filters and toggles a status across the record limit", () => {
		as("employee", "/app/my-cabinet");
		const card = widget("cabinet-requests");
		if (!fixture.tickets.length) {
			cy.window().then((win) =>
				cy.get(card).should("contain.text", win.__("Helpdesk is unavailable on this site"))
			);
			return;
		}
		cy.get(card).find(".portal-ticket-row").should("have.length", fixture.tickets.length);
		const edit = () => {
			cy.get("#page-Workspaces .dx-dashboard-menu:visible").click();
			cy.window().then((win) =>
				cy.contains("#page-Workspaces .dropdown-item:visible", win.__("Customize for Me")).click()
			);
			cy.window().then((win) =>
				cy.get(`[data-widget-id="cabinet-requests"] .dx-controls [aria-label="${win.__("Edit")}"]`).click()
			);
		};
		edit();
		cy.window().then((win) => win.frappe.ui.set_theme("light"));
		cy.get("html").should("have.attr", "data-theme", "light");
		for (const field of ["statuses", "priorities"]) {
			const control = `.modal.show .multiselect-list[data-fieldname="provider_${field}"]`;
			const text = fixture.tickets[0][field === "statuses" ? "status" : "priority"];
			cy.get(`${control} > [data-toggle="dropdown"]`).should(($toggle) => {
				const column = $toggle.closest(".control-input")[0];
				expect($toggle[0].getBoundingClientRect().width).to.be.closeTo(column.clientWidth, 1);
				expect($toggle.find(".status-text").text()).to.eq("Select");
			}).click();
			cy.get(`${control} .dropdown-input-wrapper input`).type(text);
			cy.contains(`${control} .selectable-item`, text).click();
			cy.contains(`${control} .selectable-item.selected`, text).should("be.visible");
			cy.get(".modal.show .modal-title").click();
		}
		cy.window().then((win) => win.cur_dialog.set_values({
			provider_items: 1,
			provider_statuses: fixture.tickets.map((ticket) => ticket.value),
			provider_priorities: fixture.tickets.map((ticket) => ticket.priority),
		}));
		cy.get(".modal.show .modal-footer .btn-primary").click();
		cy.window().then((win) => cy.contains(".dx-toolbar button", win.__("Save")).click());
		cy.get(".dx-toolbar").should("not.exist");
		dashboard("My Cabinet").then(({ widgets }) => {
			const requests = widgets.find(({ id }) => id === "cabinet-requests");
			expect(JSON.parse(requests.options)).to.deep.include({
				items: 1, statuses: fixture.tickets.map(({ value }) => value),
				priorities: fixture.tickets.map(({ priority }) => priority),
			});
		});
		cy.get(card).find("li").should("have.length", 1);
		cy.get(card).find("[data-ticket-status]").should("have.length", 2);
		cy.get(card).find("li").then(($row) => {
			const older = fixture.tickets.find((ticket) => !$row.text().includes(ticket.subject));
			cy.contains(`${card} button[data-ticket-status]`, older.status).click();
			cy.get(card).find("li").should("contain.text", older.subject);
			cy.contains(`${card} button[data-ticket-status]`, older.status)
				.should("have.attr", "aria-pressed", "true").focus().type("{enter}");
			cy.get(card).find("li").should("not.contain.text", older.subject);
		});
		cy.reload();
		cy.get(card).find("li").should("have.length", 1);
		edit();
		cy.window().its("cur_dialog").should((dialog) => {
			expect(dialog?.has_field("provider_statuses")).to.eq(true);
		}).then((dialog) => {
			expect(dialog.get_value("provider_statuses")).to.have.members(fixture.tickets.map((ticket) => ticket.value));
			expect(dialog.get_value("provider_priorities")).to.have.members(fixture.tickets.map((ticket) => ticket.priority));
		});
	});

	it("shows authorized descendants and excludes other and inactive employees", () => {
		as("lead", "/app/my-team");
		dashboard("My Team").then(({ widgets }) => {
			const { rows } = widgets.find((row) => row.id === "team-leave").data;
			expect(rows.map((row) => row.label)).to.include.members(["Елена Морозова", "Назар Анисимов"]);
			expect(rows.map((row) => row.label)).not.to.include.members(["Юлия Ковалева", "Иван Лебедев"]);
		});
	});

	it("groups periods by employee and switches the timeline range", () => {
		as("lead", "/app/my-team");
		cy.get('[data-portal-chart="leave"] canvas').should("exist");
		cy.window().should((win) => {
			const canvas = win.document.querySelector('[data-portal-chart="leave"]');
			const options = win.echarts.getInstanceByDom(canvas).getOption();
			const people = options.series.flatMap((entry) => entry.data);
			const employee = people.find((item) => item.name === "Елена Морозова");
			const colleague = people.find((item) => item.name === "Назар Анисимов");
			const labels = options.yAxis[0].axisLabel;
			const portrait = labels.rich["portrait" + employee.value[2]];
			expect(portrait.backgroundColor.image?.src).to.equal(new URL(fixture.portrait, win.location.origin).href);
			expect(labels.formatter(String(colleague.value[2]))).to.include("|НА}");
		});
		cy.get(widget("team-leave")).contains("button", "Год").click();
		cy.get(widget("team-leave")).find('[data-portal-range="year"]').should("exist");
		cy.get(widget("team-leave")).find('[data-portal-chart="leave"] canvas').should("exist");
		cy.window().should((win) => {
			const canvas = win.document.querySelector('[data-portal-chart="leave"]');
			const { series, xAxis } = win.echarts.getInstanceByDom(canvas).getOption();
			const format = xAxis[0].axisLabel.formatter;
			for (const instant of [Date.UTC(2026, 11, 1), Date.UTC(2027, 0, 1)]) {
				expect(format(instant)).to.equal(
					new Intl.DateTimeFormat("ru", { timeZone: "UTC", month: "short" }).format(instant),
				);
			}
			expect(series.flatMap((entry) => entry.data).filter((item) => item.name === "Елена Морозова").length)
				.to.be.at.least(2);
		});
		cy.get(widget("team-leave")).contains("button", "Четыре недели").click();
		cy.get(widget("team-leave")).find('[data-portal-range="weeks"]').should("exist");
	});

	it("resizes the leave chart with its dashboard cell and labels the period arrows", () => {
		as("lead", "/app/my-team");
		cy.viewport(1440, 960);
		const leave = widget("team-leave");
		cy.get(leave).find("button[aria-label='Предыдущий период'] svg")
			.scrollIntoView({ offset: { top: -120, left: 0 } }).should("be.visible");
		cy.get(leave).find("button[aria-label='Следующий период'] svg").should("be.visible");
		cy.get(leave).find('[data-portal-chart="leave"] canvas').should("exist");
		cy.get(leave).then(($panel) => {
			const panel = $panel[0];
			const frame = panel.closest(".grid-stack-item");
			const host = panel.querySelector('[data-portal-chart="leave"]');
			const height = host.clientHeight;
			frame.style.height = (frame.clientHeight + 96) + "px";
			cy.wrap(host).should(($host) => {
				expect($host[0].clientHeight).to.be.greaterThan(height + 50);
				expect(host.ownerDocument.defaultView.echarts.getInstanceByDom(host).getHeight())
					.to.be.closeTo($host[0].clientHeight, 2);
			});
		});
	});

	it("keeps localized widget settings across reloads", () => {
		as("lead", "/app/my-team");
		cy.get(widget("team-leave")).contains("button", "Четыре недели");
		cy.get(widget("team-feedback")).should("contain.text", "Отзывов к заполнению");
		dashboard("My Team").then(({ revision }) => {
			cy.call(api + "save_layout", {
				workspace: "My Team", revision,
				patch: JSON.stringify({ "team-feedback": { title: "Обратная связь команды" } }),
			});
		});
		cy.reload();
		cy.contains(".dinext-dashboard", "Обратная связь команды").should("be.visible");
		cy.get(widget("team-leave")).find("h3")
			.scrollIntoView({ offset: { top: -120, left: 0 } }).should("be.visible");
	});

	it("offers payroll in the catalog and omits it from the starting layout", () => {
		as("employee", "/app/my-cabinet");
		cy.get(widget("cabinet-payroll")).should("not.exist");
		cy.get(widget("cabinet-catalog")).should("not.exist");
		cy.call(api + "get_catalog", { workspace: "My Cabinet", include_records: 0 })
			.its("body.message").should((entries) => {
				expect(entries.some(({ definition }) => definition.preset === "cabinet-payroll")).to.equal(true);
			});
	});
});
