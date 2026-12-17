const dashboard = dinext_common.dashboard;

function mount(body, row) {
	const panel = document.createElement("section");
	panel.className = "widget";
	const heading = document.createElement("h3");
	heading.className = "widget-title";
	heading.textContent = row.title;
	const list = document.createElement("ul");
	list.className = "list-unstyled widget-body";
	panel.append(heading, list);
	body.append(panel);
	// A fixed leap year makes February 29 representable without sending a birth year.
	const dates = new Intl.DateTimeFormat((frappe.boot.lang || "en").replaceAll("_", "-"), {
		month: "long", day: "numeric", timeZone: "UTC",
	});
	return {
		refresh({ items }) {
			list.replaceChildren();
			for (const item of items) {
				const li = document.createElement("li");
				li.className = "d-flex justify-content-between flex-wrap py-2";
				const date = document.createElement("span");
				date.className = "text-muted";
				date.textContent = dates.format(Date.UTC(2000, item.month - 1, item.day));
				li.append(document.createTextNode(item.name), date);
				list.append(li);
			}
			if (!items.length) {
				const empty = document.createElement("li");
				empty.className = "text-muted";
				empty.textContent = __("No employee events in this period");
				list.append(empty);
			}
		},
		destroy: () => panel.remove(),
	};
}

dashboard.register("portal_birthdays", { mount });
dashboard.register("portal_anniversaries", { mount });
