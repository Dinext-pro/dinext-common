function chartOptions(chart) {
	const { labels, datasets } = chart.data;
	const bar = chart.type === "bar";
	const scroll = bar && labels.length > 8;
	const categories = {
		type: "category",
		data: labels,
		axisLabel: bar ? { width: 94, overflow: "truncate" } : { hideOverlap: true },
	};
	const values = { type: "value", min: 0, minInterval: 1 };
	return {
		backgroundColor: "transparent",
		animation: false,
		legend: { show: datasets.length > 1, type: "scroll", top: 0 },
		grid: { left: bar ? 104 : 36, right: scroll ? 32 : 18, top: bar ? 36 : 16, bottom: 30 },
		tooltip: { trigger: "axis", renderMode: "richText", confine: true },
		xAxis: bar ? values : categories,
		yAxis: bar ? { ...categories, inverse: true } : values,
		dataZoom: scroll ? [{ type: "slider", yAxisIndex: 0, startValue: 0, endValue: 7 }] : [],
		series: datasets.map(({ name, values }) => ({
			name,
			type: chart.type,
			data: values,
			barMaxWidth: 16,
			symbolSize: 6,
		})),
	};
}

dinext_common.dashboard.register("portal_attendance_chart", {
	async mount(body, { title, data: { chart, report_route } }) {
		const heading = document.createElement("h4");
		heading.className = "portal-report-title";
		heading.textContent = title;
		const plot = document.createElement("div");
		plot.className = "portal-report-plot";
		const link = document.createElement("a");
		link.className = "portal-report-link";
		link.textContent = __("Open report");
		link.href = report_route;
		link.setAttribute("aria-label", __("Open report {0}", [title]));
		body.append(heading, plot, link);
		const hasData = chart?.data?.labels?.length;
		if (!hasData || !["bar", "line"].includes(chart.type)) {
			plot.classList.add("portal-report-empty");
			const message = document.createElement("p");
			message.className = "text-muted mb-0";
			message.textContent = hasData
				? __("Open the report to view this chart.")
				: __("No workspace visits in this period.");
			plot.append(message);
			return;
		}
		plot.setAttribute("role", "img");
		plot.setAttribute("aria-label", title);
		await frappe.require("/assets/dinext_common/js/charts/dinext-charts-core.js");
		const charts = window.DinextCharts;
		await charts.load();
		if (!body.isConnected) return;
		let instance;
		const draw = () => {
			if (plot.isConnected && plot.clientWidth) instance = charts.mount(plot, chartOptions(chart));
		};
		const theme = new MutationObserver(draw);
		theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
		draw();
		return {
			resize() {
				if (instance) instance.resize();
				else draw();
			},
			destroy() {
				theme.disconnect();
				charts.dispose(plot);
			},
		};
	},
});
