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

	function timelineChart() {
		return cy.window().then((win) => win.echarts.getInstanceByDom(
			win.document.querySelector('[data-portal-chart="leave"]'),
		));
	}

	it("opens both cabinets by their Desk routes with independent widgets", () => {
		as("employee", "/app/мой-кабинет");
		cy.get(widget("cabinet-profile")).should("contain.text", "Елена Морозова")
			.find(".portal-employee-avatar img").should("be.visible");
		cy.get(widget("cabinet-earnings")).should("be.visible");
		as("lead", "/app/моя-команда");
		cy.get(widget("team-profile")).should("contain.text", "Антон Волков")
			.find(".portal-employee-avatar img").should("be.visible");
		cy.contains(widget("team-approvals") + " .portal-employee-label", "Елена Морозова")
			.find(".portal-employee-avatar img").should("be.visible");
		cy.get(widget("team-feedback")).should("be.visible");
	});

	it("loads only personal earnings and Helpdesk records", () => {
		as("employee", "/app/my-cabinet");
		dashboard("My Cabinet").then(({ widgets }) => {
			const amounts = widgets.find((row) => row.id === "cabinet-earnings").data.currencies[0].amounts;
			expect(amounts.reduce((sum, value) => sum + value, 0)).to.equal(120000);
			const requests = widgets.find((row) => row.id === "cabinet-requests").data;
			if (fixture.ticket) expect(requests.items.map((item) => item.name)).to.deep.equal([fixture.ticket]);
			else expect(requests.unavailable).to.equal("helpdesk");
		});
		cy.get(widget("cabinet-payroll")).should("be.visible");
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
		timelineChart().then((chart) => {
			const { series } = chart.getOption();
			expect(series.flatMap((entry) => entry.data).filter((item) => item.name === "Елена Морозова").length)
				.to.be.at.least(2);
		});
		cy.get(widget("team-leave")).contains("button", "Четыре недели").click();
		cy.get(widget("team-leave")).find('[data-portal-range="weeks"]').should("exist");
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
});
