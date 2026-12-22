describe("My Approvals workspace", () => {
	let fixture;
	const optionalTransitions = '.page-form input[data-fieldname="include_optional_transitions"][type="checkbox"]:enabled';

	before(() => {
		cy.task("approvalWorkspaceSeed", null, { timeout: 130000 }).then((data) => { fixture = data; });
	});

	after(() => {
		cy.task("approvalWorkspaceCleanup", null, { timeout: 180000 });
	});

	function returnToWorkspace() {
		cy.window().then((win) => win.frappe.set_route("my-approvals"));
		cy.location("pathname").should("eq", "/app/my-approvals");
	}

	function card(label, count) {
		return cy.contains(".number-widget-box", label).should(($card) => {
			expect($card.find(".number").text().trim()).to.eq(String(count));
		});
	}

	function reportSources(names) {
		cy.window().should((win) => {
			expect(win.frappe.query_report.data.map((row) => row.reference_name)).to.have.members(
				names.map((name) => fixture.prefix + name)
			);
		});
	}

	function reportTitle(name) {
		cy.window().its("frappe.query_report.report_name").should("eq", name);
		cy.window().then((win) => {
			cy.contains(".page-title:visible .title-text", win.__(name)).should("be.visible");
		});
	}

	function assertChartCanRedraw(win, options, label) {
		const wrapper = win.document.createElement("div");
		wrapper.style.cssText = "position: absolute; left: -1000px; width: 400px";
		win.document.body.append(wrapper);

		const data = { labels: ["Issue"], datasets: [{ values: [2] }] };
		const chart = win.frappe.utils.make_chart(wrapper, { type: "bar", ...options, data });
		try {
			// Invoke the resize callback before an animated frame could finish.
			chart.update(data, true);
			wrapper.style.width = "350px";
			expect(() => chart.boundDrawFn(), label + " resize during the first draw").not.to.throw();
			expect(chart.svg.getAttribute("width")).to.eq("350");

			chart.update({ labels: data.labels, datasets: [{ values: [4] }] });
			wrapper.style.width = "300px";
			expect(() => chart.boundDrawFn(), label + " resize during a data update").not.to.throw();
			expect(chart.svg.getAttribute("width")).to.eq("300");
		} finally {
			chart.destroy();
			wrapper.remove();
		}
	}

	it("shows approval counts and fractional hours as numbers in chart tooltips", () => {
		const valuesByChart = new Map([
			["Open tasks by approver", 2],
			["Open task age by approver", 4.25],
		]);
		cy.login(fixture.monitor, fixture.password);
		cy.intercept("**/api/method/dinext_common.workflow_approval.dashboard.get_chart_data", (request) => {
			const name = typeof request.body === "string"
				? new URLSearchParams(request.body).get("chart_name")
				: request.body?.chart_name;
			if (!valuesByChart.has(name)) return;
			request.continue((response) => {
				expect(response.statusCode).to.eq(200);
				response.body.message = {
					labels: ["Approval QA"],
					datasets: [{ name, values: [valuesByChart.get(name)] }],
				};
			});
		});
		cy.openDesk("/app/my-approvals");
		cy.window().then((win) => {
			for (const [name, value] of valuesByChart) {
				cy.contains(".dashboard-widget-box", win.__(name)).within(() => {
					cy.get(".frappe-chart .bar").first().scrollIntoView()
						.trigger("mousemove", { eventConstructor: "MouseEvent" });
					cy.get(".graph-svg-tip .tooltip-value").should("have.text", String(value));
				});
			}
		});
	});

	it("switches from My Approvals to the standard Approval Monitoring URL", () => {
		cy.login(fixture.monitor, fixture.password);
		cy.openDesk("/app/query-report/My%20Approvals");
		reportTitle("My Approvals");
		cy.get(optionalTransitions).should("not.be.checked");

		cy.intercept({ method: "GET", pathname: "/api/method/frappe.desk.form.load.getdoc" }, (request) => {
			if (request.query.doctype === "Report" && request.query.name === "Approval Monitoring") {
				request.alias = "monitoringDocument";
			}
		});
		cy.intercept({
			method: "GET", pathname: "/api/method/frappe.desk.query_report.run", query: { report_name: "Approval Monitoring" },
		}).as("monitoringReport");
		cy.window().then((win) => win.frappe.set_route("query-report", "Approval Monitoring"));
		cy.location("pathname").should("eq", "/app/query-report/Approval%20Monitoring");
		cy.wait("@monitoringDocument").its("request.query.name").should("eq", "Approval Monitoring");
		cy.wait("@monitoringReport").its("response.statusCode").should("eq", 200);
		reportTitle("Approval Monitoring");
		reportSources(["Earlier", "Today"]);
		cy.get(optionalTransitions).should("not.be.checked");

		cy.window().then((win) => { win.history.back(); });
		cy.location("pathname").should("eq", "/app/query-report/My%20Approvals");
		reportTitle("My Approvals");
		reportSources([]);
		cy.window().then((win) => { win.history.forward(); });
		cy.location("pathname").should("eq", "/app/query-report/Approval%20Monitoring");
		reportTitle("Approval Monitoring");
		reportSources(["Earlier", "Today"]);
	});

	it("applies filters from the standard Approval Monitoring URL", () => {
		cy.login(fixture.monitor, fixture.password);
		cy.openDesk("/app/query-report/Approval%20Monitoring?round_status=Open&include_optional_transitions=1");
		reportTitle("Approval Monitoring");
		cy.location("pathname").should("eq", "/app/query-report/Approval%20Monitoring");
		cy.window().should((win) => {
			expect(win.frappe.query_report.get_filter_value("round_status")).to.eq("Open");
		});
		cy.get(optionalTransitions).should("be.checked");
		reportSources(["Earlier", "Today", "Optional"]);
	});

	it("opens the legacy route for an English approver with the app module blocked", () => {
		cy.login(fixture.approver, fixture.password);
		cy.openDesk(`/app/${encodeURIComponent("мои-согласования")}`);
		cy.location("pathname").should("eq", "/app/my-approvals");
		cy.contains(".ce-header", "My Approvals").should("be.visible");
		cy.get(".number-widget-box").should("have.length.at.least", 4);
		cy.contains(".dashboard-widget-box", "Pending approvals by document type").should("be.visible");
		cy.window().then(async (win) => {
			const definition = await win.frappe.model.with_doc("Dashboard Chart", "Pending approvals by document type");
			assertChartCanRedraw(win, JSON.parse(definition.custom_options || "{}"), "Workspace chart");
		});
		cy.contains(".ce-header", "Approval Control").should("not.exist");
		cy.contains(".shortcut-widget-box", "Approval Monitoring").should("be.visible");
		cy.screenshot("01-my-approvals-workspace");
		card("New Approvals Today", 1).find(".widget-body").click();
		reportSources(["Today"]);
		cy.window().then((win) => {
			const { chart_options } = win.frappe.query_report;
			expect(chart_options.data.labels, "report chart labels").to.have.length(1);
			assertChartCanRedraw(win, chart_options, "Report chart");
		});
		cy.window().should((win) => expect(win.frappe.query_report.get_filter_value("created_on")).to.match(/^\d{4}-\d{2}-\d{2}$/));
		returnToWorkspace();
		card("Awaiting My Decision", 2).find(".widget-body").click();
		reportSources(["Earlier", "Today"]);
		cy.get('.page-form [data-fieldname="queue_page"]').should("not.exist");
		cy.window().should((win) => {
			const { chart } = win.frappe.query_report.raw_data;
			expect(chart.data.datasets[0].values).to.deep.eq([2]);
		});
		cy.screenshot("02-my-approvals-personal-queue");
		cy.noPermissionDialog();
		cy.get(".modal:visible").should("not.exist");
	});

	it("keeps optional targets on an opted-in report and out of Workspace totals", () => {
		cy.login(fixture.approver, fixture.password);
		cy.intercept("**/api/method/dinext_common.workflow_approval.dashboard.get_chart_data", (request) => {
			const name = typeof request.body === "string"
				? new URLSearchParams(request.body).get("chart_name")
				: request.body?.chart_name;
			if (name === "Pending approvals by document type") request.alias = "pendingChart";
		});
		cy.openDesk("/app/my-approvals");
		cy.wait("@pendingChart").its("response.body.message.datasets.0.values").should("deep.equal", [2]);
		cy.contains(".shortcut-widget-box", "My Approval Queue").click();
		cy.get(optionalTransitions).should("not.be.checked");
		reportSources(["Earlier", "Today"]);
		cy.get(optionalTransitions).check();
		reportSources(["Earlier", "Today", "Optional"]);
		returnToWorkspace();
		card("Awaiting My Decision", 2);
		cy.contains(".dashboard-widget-box", "Pending approvals by document type")
			.find(".filter-chart").click();
		cy.get(".modal:visible").should("be.visible")
			.find('[data-fieldname="include_optional_transitions"]').should("not.exist");
		cy.window().its("cur_dialog.display").should("eq", true);
		cy.get(".modal:visible .btn-modal-close").click();
		cy.get(".modal:visible").should("not.exist");
		cy.contains(".shortcut-widget-box", "My Approval Queue").click();
		cy.get(optionalTransitions).should("be.checked");
		reportSources(["Earlier", "Today", "Optional"]);
	});

	it("exposes the unchecked checkbox in every approval report", () => {
		cy.login(fixture.monitor, fixture.password);
		cy.openDesk("/app/my-approvals");
		for (const report of [
			"My Approvals", "My Approval History", "Approval Monitoring",
			"Approval Load", "Approval Duration", "Approval Deadline Discipline",
		]) {
			cy.window().then((win) => win.frappe.set_route("query-report", report));
			cy.window().its("frappe.query_report.report_name").should("eq", report);
			cy.contains('.page-form [data-fieldname="include_optional_transitions"] label', "Не обязательные переходы")
				.should("be.visible");
			cy.get(optionalTransitions).should("not.be.checked");
		}
	});

	it("keeps the decision date and source filters when drilling into history", () => {
		cy.login(fixture.approver, fixture.password);
		cy.openDesk("/app/my-approvals");
		card("Automatic Decisions in the Last 30 Days", 1).find(".widget-body").click();
		reportSources(["Automatic"]);
		returnToWorkspace();
		card("My Decisions in the Last 30 Days", 3).find(".widget-body").click();
		reportSources(["Manual", "Automatic", "Archived"]);
		cy.contains(".dt-cell", fixture.prefix + "Archived")
			.find("a")
			.should("not.exist");
		cy.screenshot("03-my-approvals-decision-history");
		cy.get(optionalTransitions).check();
		reportSources(["Manual", "Automatic", "Archived", "OptionalDecision"]);
		cy.get(optionalTransitions).uncheck();
		reportSources(["Manual", "Automatic", "Archived"]);

		for (const [field, source, expected] of [
			["to_date", "Manual", ["Manual"]],
			["from_date", "Automatic", ["Automatic", "Archived"]],
		]) {
			let day;
			cy.window().then((win) => {
				const report = win.frappe.query_report;
				const row = report.raw_data.result.find(({ reference_name }) => reference_name === fixture.prefix + source);
				day = row.event_at.slice(0, 10);
				return report.set_filter_value(field, day);
			});
			reportSources(expected);
			cy.window().should((win) => {
				const { chart } = win.frappe.query_report.raw_data;
				expect(chart.data.labels).to.deep.eq([day]);
				expect(chart.data.datasets.reduce((sum, { values }) => sum + values[0], 0)).to.eq(expected.length);
			});
			cy.window().then((win) => win.frappe.query_report.set_filter_value(field, ""));
			reportSources(["Manual", "Automatic", "Archived"]);
		}
	});

	it("filters the approval deadline trend and cards by Result", () => {
		cy.login(fixture.approver, fixture.password);
		cy.openDesk("/app/query-report/Approval%20Deadline%20Discipline");
		reportSources(["Manual", "Today"]);
		cy.window().should((win) => {
			const { chart } = win.frappe.query_report.raw_data;
			expect(chart.data.datasets[0].values).to.deep.eq([50]);
		});
		cy.get(optionalTransitions).check();
		reportSources(["Manual", "Today", "Optional"]);
		cy.get(optionalTransitions).uncheck();
		reportSources(["Manual", "Today"]);

		for (const [selection, source, percentage, overdue] of [
			["Overdue", "Today", 0, 1],
			["On Time", "Manual", 100, 0],
		]) {
			cy.get('[data-fieldname="result"] select').select(selection);
			reportSources([source]);
			cy.window().should((win) => {
				const { chart, report_summary: summary } = win.frappe.query_report.raw_data;
				expect(chart.data.datasets[0].values).to.deep.eq([percentage]);
				expect(summary.map(({ value }) => value)).to.deep.eq([percentage, overdue, 0, 0]);
			});
			cy.get(".chart-wrapper:visible svg").should("exist");
			cy.get(".report-summary:visible").should("exist");
		}
	});

	it("renders translated control widgets for a monitor in both themes", () => {
		cy.login(fixture.monitor, fixture.password);
		const chartRequests = new Set();
		cy.intercept("**/api/method/dinext_common.workflow_approval.dashboard.get_chart_data", (request) => {
			const name = typeof request.body === "string"
				? new URLSearchParams(request.body).get("chart_name")
				: request.body?.chart_name;
			chartRequests.add(name);
		});
		cy.openDesk("/app/my-approvals");
		cy.contains(".ce-header", "Мои согласования").should("be.visible");
		cy.contains(".ce-header", "Контроль").should("be.visible");
		card("Ожидают моего решения", 0);
		cy.noPermissionDialog();
		for (const theme of ["dark", "light"]) {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get(".number-widget-box").should(($cards) => {
				expect($cards.length).to.eq(12);
				$cards.each((_, card) => {
					expect(Cypress.$(card).find(".number").text().trim(), "rendered card value").to.be.ok;
				});
			});
			cy.get(".dashboard-widget-box").should(($charts) => {
				expect($charts.length).to.eq(6);
				expect(chartRequests.size).to.eq(6);
				$charts.each((_, chart) => {
					const $body = Cypress.$(chart).find(".widget-body");
					const rendered = $body.find("svg").length > 0;
					const empty = $body.find(".chart-loading-state:visible").text().trim();
					expect(rendered || /^(No Data|Нет данных)$/i.test(empty), "rendered chart").to.be.true;
				});
			});
			card("Открытые раунды", 2).should("be.visible");
			cy.screenshot(`04-approval-monitoring-workspace-ru-${theme}`);
		}
		card("Открытые раунды", 2).find(".widget-body").click();
		cy.window().should((win) => {
			expect(win.frappe.get_route()).to.deep.eq(["query-report", "Approval Monitoring"]);
			expect(win.frappe.query_report.get_filter_value("round_status")).to.eq("Open");
		});
		reportSources(["Earlier", "Today"]);
		cy.get(optionalTransitions).check();
		reportSources(["Earlier", "Today", "Optional"]);
		cy.screenshot("05-approval-monitoring-report");
		cy.noPermissionDialog();
		cy.get(".modal:visible").should("not.exist");
	});

	it("uses the report filter in approval load and both duration chart views", () => {
		cy.login(fixture.monitor, fixture.password);
		cy.openDesk("/app/my-approvals");
		const openFromWorkspace = (report) => {
			cy.window().then((win) => cy.contains(".shortcut-widget-box", win.__(report)).click());
			cy.window().its("frappe.query_report.report_name").should("eq", report);
		};
		const totalRows = (field, expected) => {
			cy.window().should((win) => {
				const rows = win.frappe.query_report.raw_data.result;
				expect(rows.reduce((sum, row) => sum + row[field], 0)).to.eq(expected);
			});
		};
		const chartTotal = (expected) => {
			cy.window().should((win) => {
				const values = win.frappe.query_report.raw_data.chart.data.datasets[0].values;
				expect(values.reduce((sum, value) => sum + value, 0)).to.eq(expected);
			});
		};

		openFromWorkspace("Approval Load");
		totalRows("open_tasks", 2);
		chartTotal(2);
		cy.get(optionalTransitions).check();
		totalRows("open_tasks", 3);
		chartTotal(3);

		returnToWorkspace();
		openFromWorkspace("Approval Duration");
		totalRows("manual_count", 1);
		cy.get(optionalTransitions).check();
		totalRows("manual_count", 2);
		cy.get(optionalTransitions).uncheck();
		totalRows("manual_count", 1);
		cy.window().then((win) => win.frappe.query_report.set_filter_value("chart", "Open rounds"));
		chartTotal(2);
		cy.get(optionalTransitions).check();
		chartTotal(3);
	});

	it("shows permitted deadline rows when the approver has no assigned group", () => {
		cy.login(fixture.approver, fixture.password);
		cy.openDesk("/app/query-report/Approval%20Deadline%20Discipline");
		cy.window().should((win) => {
			const report = win.frappe.query_report;
			const row = report.data.find(({ reference_name }) => reference_name === fixture.prefix + "Today");
			expect(row?.approver_name).to.eq("Approval QA English");
			expect(row.user_group).not.to.be.ok;
			expect(report.columns.map(({ fieldname }) => fieldname)).to.include("user_group");
		});
		cy.window().then((win) => win.frappe.query_report.set_filter_value("group_by", "user_group"));
		cy.window().should((win) => {
			const row = win.frappe.query_report.data.find(({ group }) => group === win.__("Not specified"));
			expect(row?.overdue).to.eq(1);
		});
		cy.noPermissionDialog();
	});
});
