import { employeeLabel } from "./portal/employee-avatar";

const dashboard = dinext_common.dashboard;

function mountList(body, row, render, emptyText, renderFooter) {
	const panel = document.createElement("section");
	panel.className = "widget";
	const heading = document.createElement("h3");
	heading.className = "widget-title";
	heading.textContent = row.title;
	const list = document.createElement("ul");
	list.className = "list-unstyled widget-body";
	panel.append(heading, list);
	const footer = document.createElement("div");
	if (renderFooter) panel.append(footer);
	body.append(panel);
	return {
		refresh(data) {
			list.replaceChildren();
			for (const item of data.items) {
				const li = document.createElement("li");
				li.className = "py-2";
				render(li, item);
				list.append(li);
			}
			if (!data.items.length) {
				const empty = document.createElement("li");
				empty.className = "text-muted";
				empty.textContent = emptyText;
				list.append(empty);
			}
			if (renderFooter) {
				footer.replaceChildren();
				renderFooter(footer, data);
			}
		},
		destroy: () => panel.remove(),
	};
}

function action(label, open) {
	const button = document.createElement("button");
	button.type = "button";
	button.className = "btn btn-link p-0 text-left text-wrap text-break";
	button.textContent = label;
	button.onclick = open;
	return button;
}

function muted(text) {
	const detail = document.createElement("span");
	detail.className = "text-muted";
	detail.textContent = text;
	return detail;
}

function mountOccasions(body, row) {
	// A fixed leap year makes February 29 representable without sending a birth year.
	const dates = new Intl.DateTimeFormat((frappe.boot.lang || "en").replaceAll("_", "-"), {
		month: "long",
		day: "numeric",
		timeZone: "UTC",
	});
	return mountList(
		body,
		row,
		(li, item) => {
			li.classList.add("d-flex", "justify-content-between", "flex-wrap");
			const date = dates.format(Date.UTC(2000, item.month - 1, item.day));
			li.append(employeeLabel(item.name, item.photo), muted(date));
		},
		__("No employee events in this period")
	);
}

function mountColleagues(body, row) {
	if (row.title === row.kind) row = { ...row, title: __("New Colleagues") };
	return mountList(
		body,
		row,
		(li, item) => {
			const open = action(item.name, () =>
				frappe.set_route("dinext-org-chart", { filters: { employee: [item.key] } })
			);
			li.append(employeeLabel(item.name, item.photo, open));
			const details = [item.title, item.department].filter(Boolean).join(" · ");
			if (details) {
				const line = muted(details);
				line.classList.add("d-block", "small");
				li.append(line);
			}
		},
		__("No new colleagues in this period")
	);
}

function mountUpcoming(body, row) {
	if (row.title === row.kind) row = { ...row, title: __("Upcoming Events") };
	const canOpenEvent = frappe.model.can_read("Event");
	return mountList(
		body,
		row,
		(li, item) => {
			if (canOpenEvent) {
				li.append(action(item.subject, () => frappe.set_route("Form", "Event", item.event)));
			} else {
				li.append(document.createTextNode(item.subject));
			}
			const value = item.all_day ? item.start.slice(0, 10) : item.start;
			const time = document.createElement("time");
			time.className = "d-block small text-muted";
			time.dateTime = value.replace(" ", "T");
			time.textContent = frappe.datetime.str_to_user(value);
			li.append(time);
		},
		__("No upcoming events in this period"),
		canOpenEvent && ((footer, data) => {
			footer.append(
				action(__("Open Calendar"), () => {
					frappe.set_route("List", "Event", "Calendar", "default", data.filters);
				})
			);
		})
	);
}

dashboard.register("portal_birthdays", { mount: mountOccasions });
dashboard.register("portal_anniversaries", { mount: mountOccasions });
dashboard.register("portal_new_colleagues", { mount: mountColleagues });
dashboard.register("portal_my_events", { mount: mountUpcoming });
dashboard.register("portal_upcoming_events", { mount: mountUpcoming });
