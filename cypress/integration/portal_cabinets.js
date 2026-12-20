const api = "dinext_common.dinext_dashboard.api.";
const widget = (id) => `[data-portal-widget="${id}"]`;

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

	it("shows team status and the default four-week range without changing personal settings", () => {
		as("lead", "/app/my-team");
		cy.get(widget("team-approvals")).should("contain.text", "Елена Морозова");
		cy.get(widget("team-today")).should("contain.text", "В команде");
		cy.get(widget("team-directory")).find(".portal-employee-avatar").should("have.length", 2);
		cy.get(widget("team-leave")).find('[data-portal-range="weeks"]').should("exist");
		cy.get(widget("team-leave")).contains("button", "Год").click();
		cy.get(widget("team-leave")).find('[data-portal-range="year"]').should("exist");
	});

	it("renders compact portal panels without horizontal overflow in both themes", () => {
		for (const [role, route, id] of [
			["employee", "my-cabinet", "cabinet-earnings"],
			["lead", "my-team", "team-leave"],
		]) {
			as(role, "/app/" + route);
			cy.viewport(1440, 960);
			cy.get(widget(id)).should("have.class", "portal-cabinet-panel");
			cy.get(widget(id)).find("h3").should("be.visible");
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
			if (fixture.ticket) expect(requests.items.map((item) => item.name)).to.deep.equal([fixture.ticket]);
			else expect(requests.unavailable).to.equal("helpdesk");
		});
		cy.get(widget("cabinet-payroll")).should("be.visible");
		cy.get(widget("cabinet-earnings")).find(".x.axis text").should(($labels) => {
			expect(Array.from($labels, (node) => node.textContent.trim())).to.deep.equal(["Q1", "Q2", "Q3", "Q4"]);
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
		cy.get(leave).find("button[aria-label='Предыдущий период'] svg").should("be.visible");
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
		cy.get(widget("team-leave")).should("be.visible");
	});

	it("omits the stock catalog shortcut while retaining payroll", () => {
		as("employee", "/app/my-cabinet");
		cy.get(widget("cabinet-payroll")).should("be.visible");
		cy.get(widget("cabinet-catalog")).should("not.exist");
	});
});
