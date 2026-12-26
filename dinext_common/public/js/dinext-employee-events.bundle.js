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
	if (row.kind === "portal_my_events") {
		panel.classList.add("portal-cabinet-panel", "dx-insight");
		footer.classList.add("portal-cabinet-links");
	}
	if (renderFooter) panel.append(footer);
	body.append(panel);
	return {
		refresh(data) {
			list.replaceChildren();
			for (const item of data.items) {
				const li = document.createElement("li");
				li.className = "py-2";
				render(li, item, data);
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

function chartAction(item, data) {
	return action(item.name, () => {
		const options = { filters: { employee: [item.key] } };
		if (data.node_types) options.node_types = data.node_types;
		frappe.set_route("dinext-org-chart", options);
	});
}

function mountColleagues(body, row) {
	if (row.title === row.kind) row = { ...row, title: __("New Colleagues") };
	return mountList(
		body,
		row,
		(li, item, data) => {
			li.append(employeeLabel(item.name, item.photo, chartAction(item, data)));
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

function mountAppointments(body, row) {
	if (row.title === row.kind) row = { ...row, title: __("New Appointments") };
	return mountList(
		body,
		row,
		(li, item, data) => {
			li.append(employeeLabel(item.name, item.photo, chartAction(item, data)));
			const detail = muted([
				item.designation, item.department, frappe.datetime.str_to_user(item.date),
			].filter(Boolean).join(" · "));
			detail.classList.add("d-block", "small");
			li.append(detail);
		},
		__("No new appointments in this period")
	);
}

async function openEventDetails(item, when) {
	const event = await frappe.db.get_doc("Event", item.event).catch(() => null);
	if (!event) return;
	const details = document.createElement("div");
	details.append(muted(when));
	if (event.description) {
		const description = document.createElement("p");
		description.className = "mt-2 mb-0 text-break";
		description.textContent = frappe.utils.html2text(event.description);
		details.append(description);
	}
	frappe.msgprint({
		title: frappe.utils.escape_html(event.subject || item.subject),
		message: details.outerHTML,
	});
}

function mountUpcoming(body, row) {
	if (row.title === row.kind) row = { ...row, title: __("Upcoming Events") };
	const canOpenEvent = frappe.model.can_read("Event");
	return mountList(
		body,
		row,
		(li, item) => {
			const value = item.all_day ? item.start.slice(0, 10) : item.start;
			const when = frappe.datetime.str_to_user(value);
			const target = canOpenEvent
				? document.createElement("a")
				: action(item.subject, () => openEventDetails(item, when));
			if (canOpenEvent) {
				target.className = "d-block py-2 text-break";
				target.href = frappe.utils.get_form_link("Event", item.event);
				target.textContent = item.subject;
			} else {
				target.className = "btn btn-link d-block w-100 px-0 py-2 text-left text-wrap text-break";
			}
			const time = document.createElement("time");
			time.className = "d-block small text-muted";
			time.dateTime = value.replace(" ", "T");
			time.textContent = when;
			target.append(time);
			li.classList.remove("py-2");
			li.append(target);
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
dashboard.register("portal_new_appointments", { mount: mountAppointments });
dashboard.register("portal_my_events", { mount: mountUpcoming });
dashboard.register("portal_upcoming_events", { mount: mountUpcoming });
