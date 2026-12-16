const API = "/api/method/dinext_common.organization_chart.";
let fixture;

const chart = (win) => {
	const element = win.document.querySelector(".dinext-org-chart__canvas");
	return element && win.echarts?.getInstanceByDom(element);
};

const data = (win) => chart(win)?.getOption().series?.[0]?.data || [];
const people = (win) => data(win).filter((node) => node.key).map((node) => node.key).sort();

const openChart = (options = {}) => {
	const url = new URLSearchParams(Object.entries(options).map(([key, value]) => [key, JSON.stringify(value)]));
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
