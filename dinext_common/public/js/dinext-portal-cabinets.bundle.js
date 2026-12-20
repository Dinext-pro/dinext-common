import { employeeLabel } from "./portal/employee-avatar";

const { empty, register, el: element, button, link, avatar, spark } = dinext_common.dashboard.insights;
const day = 24 * 60 * 60 * 1000;

function periodArrow(parent, direction, label, onClick) {
	const arrow = button(parent, "", onClick, "btn btn-default btn-xs portal-period-arrow");
	arrow.title = label;
	arrow.setAttribute("aria-label", label);
	arrow.innerHTML = frappe.utils.icon(direction < 0 ? "es-line-arrow-left" : "es-line-arrow-right", "sm");
	arrow.querySelector("svg")?.setAttribute("aria-hidden", "true");
	return arrow;
}

function links(parent, items) {
	if (items?.some(Boolean)) {
		const bar = element(parent, "div", "", "portal-cabinet-links");
		for (const item of items) link(bar, item);
	}
}

function formatDate(value) {
	return value ? frappe.datetime.str_to_user(String(value).slice(0, 10)) : "";
}

function list(parent, items, message, render) {
	if (!items.length) {
		empty(parent, message);
		return;
	}
	const group = element(parent, "ul", "", "list-group list-group-flush");
	for (const item of items) {
		render(element(group, "li", "", "list-group-item px-0 py-2 bg-transparent"), item);
	}
}

function periodControls(parent, year, change) {
	const bar = element(parent, "div", "", "portal-cabinet-period");
	periodArrow(bar, -1, __("Previous Year"), () => change({ year: year - 1 }));
	element(bar, "strong", String(year), "mx-2");
	periodArrow(bar, 1, __("Next Year"), () => change({ year: year + 1 }));
}

function dateShift(value, offset) {
	return new Date(new Date(value + "T00:00:00Z").getTime() + day * offset).toISOString().slice(0, 10);
}

function cash(amount, currency) {
	return frappe.format(amount, { fieldtype: "Currency", options: currency });
}

function payroll(parent, data) {
	element(parent, "div", String(data.year), "portal-cabinet-period-label");
	if (!data.currencies.length) empty(parent, __("No submitted salary slips"));
	const quarters = [__("Q1"), __("Q2"), __("Q3"), __("Q4")];
	const labels = quarters.map((_, index) => __("Q{0}", [index + 1]));
	const charts = data.currencies.map(({ currency, amounts }) => {
		element(parent, "div", currency, "text-muted small");
		return new frappe.Chart(element(parent, "div"), {
			type: "bar",
			height: 137,
			colors: [getComputedStyle(parent).getPropertyValue("--dx-accent").trim()],
			axisOptions: { seriesLabelSpaceRatio: 0.95 },
			data: { labels, datasets: [{ values: amounts }] },
			tooltipOptions: {
				formatTooltipX: (label) => quarters[labels.indexOf(label)] || label,
				formatTooltipY: (value) => cash(value, currency),
			},
		});
	});
	links(parent, data.links);
	return { destroy: () => charts.forEach((chart) => chart.destroy?.()) };
}

function deskLocale() {
	return (frappe.boot.lang || "en").replaceAll("_", "-");
}

function epoch(value) {
	return new Date(value + "T00:00:00Z").getTime();
}

function timelineSeries(data, label, kind, color, offset) {
	const points = data.rows.flatMap((row, index) =>
		row.periods.filter((period) => period.kind === kind).map((period) => ({
			value: [epoch(period.from_date), epoch(period.to_date) + day, index],
			period,
			name: row.label,
			photo: row.photo,
		}))
	);
	return {
		name: label,
		type: "custom",
		data: points,
		encode: { x: [0, 1], y: 2 },
		itemStyle: { color },
		renderItem(params, api) {
			const first = api.coord([api.value(0), api.value(2)]);
			const last = api.coord([api.value(1), api.value(2)]);
			const rowHeight = Math.abs(api.size([0, 1])[1]);
			const shape = echarts.graphic.clipRectByRect({
				x: first[0],
				y: first[1] + (offset - 0.14) * rowHeight,
				width: Math.max(1, last[0] - first[0]),
				height: rowHeight * 0.28,
			}, params.coordSys);
			return shape && { type: "rect", shape, style: api.style() };
		},
	};
}

function timelinePortraits(chart, rows) {
	const size = 18;
	const gap = 6;
	const images = new Map();
	const { yAxis, grid } = chart.getOption();
	const width = yAxis[0].axisLabel.width;
	chart.setOption({ grid: { left: grid[0].left + size + gap } });

	function refresh() {
		const theme = getComputedStyle(document.documentElement);
		const rich = { employeeName: { width, padding: [0, 0, 0, gap], align: "left", overflow: "truncate" } };
		const captions = rows.map((row, index) => {
			const image = images.get(row.photo);
			const ready = image?.complete && image.naturalWidth;
			const token = "portrait" + index;
			rich[token] = {
				width: size, height: size, lineHeight: size, borderRadius: size / 2, fontSize: 9,
				backgroundColor: ready ? { image } : theme.getPropertyValue("--avatar-frame-bg").trim(),
			};
			const initials = ready ? " " : frappe.get_abbr(row.label).replace(/[{}|]/g, "");
			const name = (row.label || "").replace(/[{}|\r\n]/g, " ");
			return "{" + token + "|" + initials + "}{employeeName|" + name + "}";
		});
		chart.setOption({
			yAxis: { axisLabel: { width: width + size + gap, rich, formatter: (index) => captions[index] || "" } },
		});
	}

	let frame = null;
	for (const { photo } of rows) {
		if (!photo || images.has(photo)) continue;
		const image = new Image();
		images.set(photo, image);
		image.onload = () => {
			if (frame !== null) return;
			frame = requestAnimationFrame(() => {
				frame = null;
				refresh();
			});
		};
		image.src = photo;
	}
	refresh();
	return {
		refresh,
		destroy() {
			if (frame !== null) cancelAnimationFrame(frame);
			for (const image of images.values()) image.onload = null;
		},
	};
}

async function timeline(parent, data, change) {
	const bar = element(parent, "div", "", "portal-cabinet-period");
	bar.dataset.portalRange = data.mode;
	const year = +data.first.slice(0, 4);
	const today = frappe.datetime.get_today();
	const anchor = data.mode === "year" && today >= data.first && today <= data.last ? today : data.first;
	const yearButton = button(bar, __("Year"), () => change({ range: "year", year }));
	const weeksButton = button(bar, __("Four Weeks"), () => change({ range: "weeks", start: anchor }));
	yearButton.setAttribute("aria-pressed", String(data.mode === "year"));
	weeksButton.setAttribute("aria-pressed", String(data.mode === "weeks"));
	const go = (direction) => data.mode === "year"
		? change({ year: +data.first.slice(0, 4) + direction })
		: change({ start: dateShift(data.first, direction * 28) });
	const arrows = element(bar, "div", "", "portal-leave-arrows");
	periodArrow(arrows, -1, __("Previous Period"), () => go(-1));
	periodArrow(arrows, 1, __("Next Period"), () => go(1));
	element(parent, "div", [formatDate(data.first), formatDate(data.last)].join(" – "), "portal-cabinet-period-label");
	if (!data.rows.length) {
		empty(parent, __("No team leave in this period"));
		links(parent, data.links);
		return;
	}
	const region = element(parent, "div", "", "portal-leave-region");
	const host = element(region, "div", "", "portal-leave-canvas");
	host.dataset.portalChart = "leave";
	links(parent, data.links);

	await frappe.require("/assets/dinext_common/js/charts/dinext-charts-core.js");
	await DinextCharts.load();
	if (!host.isConnected) return;

	const colors = () => {
		const css = getComputedStyle(document.documentElement);
		const color = (token, fallback) => css.getPropertyValue(token).trim() || fallback;
		return {
			text: { color: color("--text-color", "#41474d") },
			axis: { color: color("--text-muted", "#687178") },
			surface: color("--fg-color", "#fff"),
			border: color("--border-color", "#dce1e6"),
			approved: color("--green-500", "#268779"),
			planned: "#7864da",
		};
	};
	const palette = colors();
	// Period bounds and series both represent calendar days at midnight UTC.
	const labels = { ...palette.axis };
	if (data.mode === "year") {
		const month = new Intl.DateTimeFormat(deskLocale(), { month: "short", timeZone: "UTC" });
		labels.formatter = (value) => month.format(value);
	}
	const chart = DinextCharts.mount(host, {
		useUTC: data.mode === "year",
		animation: false,
		backgroundColor: "transparent",
		textStyle: palette.text,
		grid: { left: 109, right: 18, bottom: 54, top: 12 },
		legend: { bottom: 4, left: 0, textStyle: palette.axis },
		xAxis: { type: "time", min: epoch(data.first), max: epoch(data.last) + day, axisLabel: labels },
		yAxis: {
			type: "category", inverse: true, data: data.rows.map((_, index) => String(index)),
			axisLabel: { ...palette.axis, width: 98, overflow: "truncate", formatter: (index) => data.rows[index]?.label || "" },
		},
		dataZoom: data.rows.length > 8 ? [{ type: "slider", yAxisIndex: 0, startValue: 0, endValue: 7 }] : [],
		tooltip: {
			backgroundColor: palette.surface,
			borderColor: palette.border,
			textStyle: palette.text,
			formatter({ data: item }) {
				const tooltip = document.createElement("div");
				tooltip.append(employeeLabel(item.name, item.photo));
				element(tooltip, "div", formatDate(item.period.from_date) + " – " + formatDate(item.period.to_date));
				return tooltip;
			},
		},
		series: [
			timelineSeries(data, __("Approved"), "approved", palette.approved, -0.17),
			timelineSeries(data, __("Planned"), "planned", palette.planned, 0.17),
		],
	});
	const portraits = timelinePortraits(chart, data.rows);
	chart.on("click", ({ data: item }) => frappe.set_route(...item.period.route));
	const theme = new MutationObserver(() => {
		const palette = colors();
		chart.setOption({
			textStyle: palette.text,
			legend: { textStyle: palette.axis },
			xAxis: { axisLabel: palette.axis },
			yAxis: { axisLabel: palette.axis },
			tooltip: { backgroundColor: palette.surface, borderColor: palette.border, textStyle: palette.text },
			series: [palette.approved, palette.planned].map((color) => ({ itemStyle: { color } })),
		});
		portraits.refresh();
	});
	theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
	const size = new ResizeObserver(() => {
		if (host.clientWidth && host.clientHeight) chart.resize();
	});
	size.observe(host);
	return {
		destroy() {
			size.disconnect();
			theme.disconnect();
			portraits.destroy();
			DinextCharts.dispose(host);
		},
	};
}

const handlers = {
	portal_profile(container, data) {
		container.classList.add("portal-employee-label");
		avatar(container, data.name, data.photo);
		const parent = element(container, "div", "", "portal-employee-profile-details");
		const name = element(parent, "strong", data.employee ? "" : data.name);
		if (data.employee) {
			const anchor = element(name, "a", data.name);
			anchor.href = "/app/employee/" + encodeURIComponent(data.employee);
		}
		const details = data.details.filter(Boolean);
		if (details.length) element(parent, "span", " · " + details.join(" · "), "text-muted");
	},
	portal_action(parent, data) {
		if (data.link) link(parent, data.link, "btn btn-default btn-sm");
		else empty(parent, __("This action is unavailable"));
	},
	portal_earnings: payroll,
	portal_balance(parent, data, change) {
		// Float formatters in Desk may return HTML. The metric uses plain text.
		const days = new Intl.NumberFormat(deskLocale(), {
			style: "unit", unit: "day", unitDisplay: "short", maximumFractionDigits: 2,
		});
		periodControls(parent, data.year, change);
		if (data.upcoming) {
			const leave = data.upcoming;
			link(parent, {
				label: __("Next leave · {0} – {1}", [formatDate(leave.from_date), formatDate(leave.to_date)]),
				parts: ["Form", "Leave Application", leave.name],
			});
		}
		list(parent, data.balances, __("No leave allocation in this year"), (row, item) => {
			const value = item.days == null ? "—" : days.format(item.days);
			element(row, "strong", value, "portal-cabinet-metric");
			element(row, "span", item.label, "text-muted ml-2");
		});
		links(parent, data.links);
	},
	portal_training(parent, data) {
		if (data.event) {
			link(parent, { label: data.event.label, parts: data.event.route });
			element(parent, "div", formatDate(data.event.starts_at), "text-muted small");
		} else empty(parent, __("No upcoming sessions"));
		links(parent, data.links);
	},
	portal_requests(parent, data) {
		const counts = Object.entries(data.statuses || {});
		if (counts.length) {
			const group = element(parent, "div", "", "dx-entry flex-wrap");
			for (const [status, count] of counts) element(group, "span", status + " · " + count, "indicator-pill gray");
		}
		list(parent, data.items, __("No requests yet"), (row, item) => {
			link(row, { label: item.label, url: "/helpdesk/my-tickets/" + encodeURIComponent(item.name) });
			element(row, "span", item.status, "indicator-pill gray ml-2");
		});
		links(parent, data.links);
	},
	portal_team_leave: timeline,
	portal_energy(parent, data) {
		element(parent, "div", format_number(data.balance, null, 0), "dx-metric");
		if (data.series) {
			const signed = (data.month > 0 ? "+" : "") + format_number(data.month, null, 0);
			element(parent, "span", __("{0} this month", [signed]), data.month < 0 ? "dx-negative" : "dx-meta");
			spark(parent, data.series);
			element(parent, "span", __("Weekly change · {0} weeks", [data.series.length]), "dx-meta");
		}
		links(parent, [data.link]);
	},
	portal_achievements(parent, data) {
		list(parent, data.items, __("No points recorded yet"), (row, item) => {
			const line = element(row, "div", "", "dx-line");
			element(line, "span", item.label);
			element(line, "strong", (item.points > 0 ? "+" : "") + item.points, item.points < 0 ? "dx-negative" : "dx-positive");
			element(row, "div", formatDate(item.date), "dx-meta");
		});
		links(parent, [data.link]);
	},
	portal_approvals(parent, data) {
		if (data.count) {
			const totals = element(parent, "div", "", "dx-line");
			element(totals, "strong", __("Pending decisions · {0}", [data.count]));
			if (data.overdue) element(totals, "span", __("Overdue · {0}", [data.overdue]), "dx-negative");
		}
		list(parent, data.items, __("No decisions pending"), (row, item) => {
			const line = element(row, "div", "", "dx-line");
			const identity = item.from_date ? employeeLabel(item.label, item.photo, null) : line;
			if (identity !== line) line.append(identity);
			link(identity, { label: item.label, parts: item.route });
			const dates = item.from_date ? formatDate(item.from_date) + " – " + formatDate(item.to_date) : item.kind;
			element(line, "span", dates, "dx-meta");
			if (item.due) element(row, "span", __("Due {0}", [frappe.datetime.str_to_user(item.due)]),
				item.overdue ? "dx-negative" : "dx-meta");
		});
		links(parent, data.links);
	},
	portal_team_today(parent, data) {
		const line = element(parent, "div", "", "dx-line");
		element(line, "strong", __("Team size · {0}", [data.count]));
		if (data.today != null) element(line, "span", __("On leave · {0}", [data.today]), "dx-meta");
		if (data.peak) {
			element(parent, "div", __("{0} people on leave on {1}", [data.peak.count, formatDate(data.peak.day)]), "dx-meta");
		}
		if (data.today == null) return;
		list(parent, data.items, __("No approved leave in this period"), (row, item) => {
			const line = element(row, "div", "", "dx-line");
			const identity = employeeLabel(item.label, item.photo, null);
			link(identity, { label: item.label, parts: item.route });
			line.append(identity);
			const when = item.from_date <= data.today_date
				? (item.returns ? __("Back {0}", [formatDate(item.returns)]) : __("Through {0}", [formatDate(item.to_date)]))
				: formatDate(item.from_date) + " – " + formatDate(item.to_date);
			element(line, "span", item.half_day ? __("Half day · {0}", [when]) : when, "dx-meta");
		});
	},
	portal_team_directory(parent, data) {
		const grid = element(parent, "div", "", "dx-roster");
		for (const item of data.items) {
			const entry = element(grid, "div", "", "dx-entry");
			avatar(entry, item.label, item.photo);
			const text = element(entry, "div");
			link(text, { label: item.label, parts: item.route });
			if (item.detail) element(text, "div", item.detail, "dx-meta");
		}
		links(parent, data.links);
	},
	portal_team_training(parent, data) {
		list(parent, data.items, __("No upcoming sessions"), (row, item) => {
			link(row, { label: item.label, parts: item.route });
			element(row, "div", __("{0} · Participants from the team: {1}", [formatDate(item.start), item.count]), "dx-meta");
		});
		links(parent, data.links);
	},
	portal_goals(parent, data) {
		list(parent, data.items, __("No team goals"), (row, item) => {
			link(row, { label: item.label, parts: item.route });
			if (item.employee) {
				const identity = employeeLabel(item.employee, item.photo);
				identity.classList.add("text-muted", "small", "ml-2");
				row.append(identity);
			}
			const progress = element(row, "progress", "", "w-100");
			progress.value = item.progress;
			progress.max = 100;
			progress.setAttribute("aria-label", item.label);
		});
		links(parent, data.links);
	},
	portal_feedback(parent, data) {
		element(parent, "strong", __("{0} reviews to complete", [data.count]), "portal-cabinet-metric");
		links(parent, data.links);
	},
};

for (const [kind, handler] of Object.entries(handlers)) {
	register(kind, handler, { card: !["portal_profile", "portal_action"].includes(kind) });
}
