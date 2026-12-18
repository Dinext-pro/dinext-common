const API = "/api/method/dinext_common.portal.organization_chart.";
let fixture;

const chart = (win) => {
	const element = win.document.querySelector(".dinext-org-chart__canvas");
	return element && win.echarts?.getInstanceByDom(element);
};

const data = (win) => chart(win)?.getOption().series?.[0]?.data || [];
const people = (win) => data(win).filter((node) => node.key).map((node) => node.key).sort();

const openChart = (options = {}) => {
	const url = new URLSearchParams(Object.entries(options).map(([key, value]) => [key, typeof value === "string" ? value : JSON.stringify(value)]));
	cy.openDesk("/app/dinext-org-chart?" + url.toString());
	cy.get(".dinext-org-chart__canvas").should("be.visible");
	cy.window().should((win) => expect(data(win), "ECharts graph").not.to.be.empty);
};

const field = (name) => cy.get('.dinext-org-chart-filters .frappe-control[data-fieldname="' + name + '"]');

const choose = (name, values, clear = false) => {
	field(name).find("[data-toggle=dropdown]").click();
	field(name).find(".selectable-item").should("have.length.above", 0);
	if (clear) field(name).find(".clear-selections").click();
	values.forEach((value) => {
		field(name).find('[data-value="' + encodeURIComponent(value) + '"]').click();
	});
	field(name).find("[data-toggle=dropdown]").click();
};

const coordinate = (win, item) => chart(win).convertToPixel({ seriesId: "organization" }, [item.x, item.y]);
const assertRoutes = (win, horizontal) => {
	const instance = chart(win);
	const model = instance.getModel().getSeriesByIndex(0);
	const option = instance.getOption().series[0];
	const cards = option.data.filter((node) => node.name);
	const nodes = new Map(option.data.map((node) => [node.id, node]));
	let bends = 0;
	model.getGraph().eachEdge((edge) => {
		const [start, end, corner] = edge.getLayout();
		const axial = (a, b) => Math.abs(a[0] - b[0]) < 0.01 || Math.abs(a[1] - b[1]) < 0.01;
		if (corner) {
			expect(axial(start, corner) && axial(corner, end), "right angle").to.equal(true);
			expect(Math.hypot(start[0] - corner[0], start[1] - corner[1]), "corner radius").to.be.at.most(8);
			bends += 1;
		} else {
			expect(axial(start, end), "straight axial segment").to.equal(true);
		}
	});
	expect(bends, "rounded bends").to.be.greaterThan(0);
	const arrows = option.links.filter((link) => link.symbol?.[1] === "arrow");
	expect(arrows, "arrowheads").not.to.be.empty;
	arrows.forEach((arrow) => {
		const port = nodes.get(arrow.target);
		expect(cards.some((card) => horizontal
			? Math.abs(port.x - (card.x - card.symbolSize[0] / 2)) < 0.01 && port.y === card.y
			: Math.abs(port.y - (card.y - card.symbolSize[1] / 2)) < 0.01 && port.x === card.x),
		"arrow attached to a card").to.equal(true);
	});
};

const toolbox = (icon) => cy.window().then((win) => {
	const graph = chart(win);
	const model = graph.getModel().getComponent("toolbox");
	const path = graph.getViewOfComponentModel(model)._features[icon].model.iconPaths[icon];
	const rect = path.getBoundingRect();
	const [x, y] = path.transformCoordToGlobal(rect.x + rect.width / 2, rect.y + rect.height / 2);
	cy.get(".dinext-org-chart__canvas").click(x, y);
});

describe("Dinext Organization Chart", () => {
	before(() => cy.task("organizationChartSeed", null, { log: false }).then((seed) => { fixture = seed; }));
	after(() => { if (fixture) cy.task("organizationChartCleanup", fixture.run); });

	it("opens the translated Portal chart from a saved selection", () => {
		cy.login(fixture.restricted, fixture.password);
		openChart({ filters: { employee: [fixture.alina] } });
		cy.get("#page-dinext-org-chart .page-title .title-text").should("contain.text", "Оргструктура");
		field("designation").find(".dinext-org-chart-filter-label").should("have.text", "Должность");
		field("department").find(".dinext-org-chart-filter-label").should("have.text", "Подразделение");
		cy.window().should((win) => {
			expect(people(win)).to.deep.equal([fixture.alina]);
			const tools = chart(win).getOption().toolbox[0].feature;
			expect(tools.myZoomIn.title).to.equal("Увеличить масштаб");
			expect(tools.myZoomOut.title).to.equal("Уменьшить масштаб");
		});
		cy.request({
			url: "/api/method/frappe.desk.desk_page.getpage", qs: { name: "dinext-org-chart" },
		}).its("body.docs.0.module").should("eq", "Dinext Portal");
	});

	it("navigates from a branch card to its manager", () => {
		cy.login(fixture.viewer, fixture.password);
		openChart({ filters: { employee: [fixture.alina, fixture.lead] } });
		cy.window().then((win) => {
			const [x, y] = coordinate(win, data(win).find((item) => item.key === fixture.alina));
			cy.get(".dinext-org-chart__canvas").click(x, y);
		});
		cy.get(".dinext-org-chart__person").should("have.text", "Алина Сафронова");
		cy.contains(".dinext-org-chart__relative", "Олег Антонов").click();
		cy.get(".dinext-org-chart__person").should("have.text", "Олег Антонов");
		cy.contains(".dinext-org-chart__relative", "Алина Сафронова").should("be.visible");
	});

	it("shows large initials and distinct icons for all organizational levels", () => {
		cy.login(fixture.viewer, fixture.password);
		openChart({ filters: { company: [fixture.company], branch: [fixture.north, fixture.south] } });
		cy.window().should((win) => {
			const items = data(win);
			const portrait = items.find((item) => item.portraitFor === fixture.alina);
			expect(portrait.symbolSize).to.equal(64);
			expect(portrait.label.formatter).to.equal("{initials|АС}");
			const rich = chart(win).getOption().series[0].label.rich;
			const icons = ["company", "branch", "department"].map((type) => {
				const icon = items.find((node) => node.icon === type);
				expect(icon, type).to.exist;
				return rich[icon.image].backgroundColor.image;
			});
			icons.forEach((icon) => expect(icon).to.match(/^data:image\/svg\+xml,/));
			expect(new Set(icons).size).to.equal(3);
		});
	});

	it("rounds structural and reporting arrows without diagonal segments", () => {
		cy.login(fixture.viewer, fixture.password);
		openChart({ filters: { company: [fixture.company] } });
		cy.window().should((win) => assertRoutes(win, false));
		toolbox("myHorizontal");
		cy.window().should((win) => assertRoutes(win, true));

		openChart({ filters: { employee: [fixture.alina, fixture.lead] }, orientation: "horizontal" });
		cy.window().then((win) => {
			const [x, y] = coordinate(win, data(win).find((item) => item.key === fixture.alina));
			cy.get(".dinext-org-chart__canvas").click(x, y);
		});
		cy.get(".dinext-org-chart__person").should("have.text", "Алина Сафронова");
		cy.window().should((win) => {
			const series = chart(win).getOption().series[0];
			const employee = series.data.find((item) => item.key === fixture.alina);
			const report = series.links.filter((link) => link.lineStyle.type === "dashed");
			expect(report.length, "reporting chain segments").to.be.greaterThan(1);
			const arrow = report.find((link) => link.symbol?.[1] === "arrow");
			const target = series.data.find((item) => item.id === arrow.target);
			expect(target.x).to.be.closeTo(employee.x + employee.symbolSize[0] / 2, 0.01);
			expect(target.y).to.be.closeTo(employee.y + 22, 0.01);
		});
	});

	it("combines all five filters with multiple selections", () => {
		cy.login(fixture.viewer, fixture.password);
		openChart({ filters: { company: [fixture.company] } });
		choose("branch", [fixture.north, fixture.south]);
		choose("department", [fixture.division]);
		choose("designation", [fixture.analyst]);
		cy.window().should((win) => expect(people(win)).to.deep.equal([fixture.alina, fixture.vera].sort()));
		choose("employee", [fixture.alina, fixture.vera]);
		cy.window().should((win) => expect(people(win)).to.deep.equal([fixture.alina, fixture.vera].sort()));
		choose("employee", [fixture.vera], true);
		cy.window().should((win) => expect(people(win)).to.deep.equal([fixture.vera]));
	});

	it("hides an intermediate level and restores the saved view", () => {
		cy.login(fixture.viewer, fixture.password);
		openChart({ filters: { employee: [fixture.alina] }, node_types: ["branch", "employee"] });
		cy.window().should((win) => {
			const ids = data(win).map((node) => node.id);
			expect(ids.some((id) => id.startsWith('["branch",'))).to.equal(true);
			expect(ids.some((id) => id.startsWith('["department",'))).to.equal(false);
			expect(people(win)).to.deep.equal([fixture.alina]);
		});
		choose("node_types", ["employee"], true);
		cy.window().should((win) => {
			expect(people(win)).to.deep.equal([fixture.alina]);
			expect(data(win).some((item) => item.id.startsWith('["branch",'))).to.equal(false);
		});
	});

	it("uses the miniature navigator and exports the visible chart as PNG", () => {
		cy.login(fixture.viewer, fixture.password);
		openChart({ filters: { company: [fixture.company] }, node_types: ["company", "branch", "employee"] });
		const viewport = (win) => chart(win).convertToPixel({ seriesId: "organization" }, [0, 0]);
		toolbox("myFit");
		toolbox("myZoomIn");
		cy.window().then((win) => {
			const graph = chart(win);
			const thumb = graph.getViewOfComponentModel(graph.getModel().getComponent("thumbnail"));
			const handles = [];
			thumb.group.traverse((item) => { if (item.cursor === "grab") handles.push(item); });
			const handle = handles.sort((a, b) => a.getBoundingRect().width - b.getBoundingRect().width)[0];
			const bounds = handle.getBoundingRect();
			const [x, y] = handle.transformCoordToGlobal(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
			const before = viewport(win);
			cy.get(".dinext-org-chart__canvas canvas")
				.first().trigger("mousedown", x, y, { button: 0, buttons: 1 })
				.trigger("mousemove", x + 20, y - 10, { button: 0, buttons: 1 })
				.trigger("mouseup", x + 20, y - 10, { button: 0, buttons: 0 });
			cy.window().should((w) => expect(viewport(w)).not.to.deep.equal(before));
			const captured = [];
			const dispatch = win.HTMLAnchorElement.prototype.dispatchEvent;
			cy.stub(win.HTMLAnchorElement.prototype, "dispatchEvent").callsFake(function (event) {
				if (this.download.endsWith(".png")) {
					captured.push(this.href);
					return true;
				}
				return dispatch.call(this, event);
			});
			toolbox("saveAsImage");
			cy.window().should((window) => {
				const instance = chart(window);
				expect(instance.getOption().tooltip[0].renderMode).to.equal("html");
				const paintedText = instance.getZr().storage.getDisplayList(true)
					.filter((element) => element.type === "tspan").map((element) => element.style.text);
				expect(paintedText).not.to.include("Save as Image");
			});
			cy.wrap(captured).should((images) => {
				expect(images).to.have.length(1);
				expect(images[0]).to.match(/^data:image\/png;base64,iVBOR/);
			});
		});
	});

	it("keeps restricted employees out of the chart, suggestions, and direct lookup", () => {
		cy.login(fixture.restricted, fixture.password);
		openChart({ filters: { company: [fixture.company] } });
		cy.window().should((win) => expect(people(win)).not.to.include(fixture.hidden));
		cy.request({
			url: API + "get_filter_options", qs: { field: "employee", query: "Николай" },
		}).its("body.message").should("be.empty");
		cy.request({
			url: API + "get_employee_context", qs: { employee: fixture.hidden }, failOnStatusCode: false,
		}).its("status").should("eq", 403);
	});
});

describe("Employee event privacy", () => {
	it("offers separate birthday and anniversary settings with an opt-in audience", () => {
		cy.login();
		cy.openDesk("/app/portal-employee-event-settings");
		cy.get('.frappe-control[data-fieldname="birthday_enabled"]:visible').should("exist");
		cy.get('.frappe-control[data-fieldname="anniversary_enabled"]:visible').should("exist");
		cy.get('.frappe-control[data-fieldname="birthday_policy"]:visible').should("exist");
	});
	it("keeps both reusable widgets private until configured", () => {
		cy.login();
		cy.openDesk("/app/dinext");
		for (const kind of ["portal_birthdays", "portal_anniversaries"]) {
			cy.call("dinext_common.dinext_dashboard.api.preview_widget", {
				workspace: "Dinext", definition: JSON.stringify({ kind }),
			}, { failOnStatusCode: false }).then(({ status }) => {
				expect(status).to.equal(403);
			});
		}
	});
});
