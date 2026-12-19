(() => {
	const PAGE = "staff-records";
	const RPC = "dinext_common.portal.staff_records.";
	const labels = {
		directory: "Справочник сотрудников",
		resource: "Материалы портала",
		certificate: "Сертификаты обучения",
		leave: "График отпусков",
	};
	const fields = {
		directory: [
			["display_name", "Сотрудник", "Data", true], ["job_title", "Должность", "Data", true],
			["org_unit", "Подразделение", "Data", true], ["office", "Филиал", "Data"],
			["work_email", "Рабочая почта", "Data"], ["search_terms", "Поисковые слова", "Small Text"],
		],
		resource: [
			["resource_title", "Материал", "Data"], ["summary", "Краткое описание", "Small Text"],
			["company", "Организация", "Data"], ["source_url", "Открыть в DMS", "URL"],
			["action_url", "Перейти к услуге или разделу", "URL"],
		],
		certificate: [
			["certificate_title", "Сертификат", "Data", true],
			["employee", "Сотрудник", "Link", true, "Employee"],
			["training_event", "Курс", "Link", true, "Training Event"], ["issued_on", "Дата выдачи", "Date", true],
			["training_result", "Результат обучения", "Link", false, "Training Result", true],
		],
		leave: [
			["plan_title", "Период", "Data", true], ["employee", "Сотрудник", "Link", true, "Employee"],
			["company", "Организация", "Link", true, "Company"],
			["department", "Подразделение", "Link", false, "Department", true],
			["from_date", "С", "Date", true], ["to_date", "По", "Date", true],
			["plan_status", "Вид периода", "Data", false, null, true],
			["source_leave", "Проведённая заявка", "Link", false, "Leave Application", true],
		],
	};
	const route = (kind, key) => key ? [PAGE, kind, key] : [PAGE, kind];
	const request = (method, args) => frappe.call({ method: RPC + method, args }).then((result) => result.message);
	const native_url = (source) => {
		try {
			const address = new URL(source, window.location.origin);
			return ["https:", "http:"].includes(address.protocol) ? address.href : "";
		} catch { return ""; }
	};
	const open_link = (label, path, parent) => $("<a>").text(label).attr("href", path).appendTo(parent);

	function record_form(widget, kind, record, refresh) {
		const action = record?.name ? "Сохранить" : "Создать";
		const dialog = new frappe.ui.Dialog({
			title: labels[kind],
			fields: fields[kind].map(([fieldname, label, fieldtype, reqd, options, read_only]) => ({
				fieldname, label, fieldtype: fieldtype === "URL" ? "Data" : fieldtype,
				reqd: Number(Boolean(reqd)), options, read_only: Number(Boolean(read_only)),
				default: record?.[fieldname],
			})),
			primary_action_label: action,
			primary_action: async (values) => {
				const row = await request("save_record", { kind, name: record?.name, values: JSON.stringify(values) });
				dialog.hide();
				if (record?.name) refresh();
				else frappe.set_route(...route(kind, row.name));
			},
		});
		dialog.show();
	}

	function attach(kind, row, refresh) {
		const input = document.createElement("input");
		input.type = "file";
		input.accept = kind === "certificate" ? ".pdf" : "image/png,image/jpeg,image/webp";
		input.addEventListener("change", async () => {
			if (!input.files.length) return;
			const data = new FormData();
			data.append("file", input.files[0]);
			data.append("kind", kind);
			data.append("name", row.name);
			const response = await fetch("/api/method/" + RPC + "upload_attachment", {
				method: "POST", headers: { "X-Frappe-CSRF-Token": frappe.csrf_token }, body: data,
			});
			if (!response.ok) return frappe.msgprint("Файл не удалось загрузить.");
			refresh();
		});
		input.click();
	}

	function detail(widget, kind, row, refresh) {
		widget.set_title(row[fields[kind][0][0]]);
		widget.add_inner_button("К списку", () => frappe.set_route(...route(kind)));
		const main = widget.main;
		const body = $("<section>").addClass("staff-record-detail").appendTo(main);
		$("<h2>").text(row[fields[kind][0][0]]).appendTo(body);
		if (kind === "directory" && row.photo?.startsWith("/files/")) {
			$("<img>").attr({ src: row.photo, alt: row.display_name, width: "112" }).appendTo(body);
		}
		const values = $("<dl>").appendTo(body);
		for (const [key, label, type] of fields[kind].slice(1)) {
			if (!row[key]) continue;
			$("<dt>").text(label).appendTo(values);
			const node = $("<dd>").appendTo(values);
			if (type === "URL" && native_url(row[key])) open_link(label, native_url(row[key]), node);
			else node.text(row[key]);
		}
		if (kind === "certificate" && row.certificate_file) {
			open_link("Скачать PDF", "/api/method/" + RPC + "download_certificate?name="
				+ encodeURIComponent(row.name), body);
		}
		if ((row.actions || []).includes("write")) {
			widget.set_primary_action("Редактировать", () => record_form(widget, kind, row, refresh));
			if (["directory", "certificate"].includes(kind)) {
				widget.add_inner_button(kind === "certificate" ? "Прикрепить PDF" : "Загрузить фото",
					() => attach(kind, row, refresh));
			}
		}
		if ((row.actions || []).includes("submit")) {
			widget.add_inner_button("Согласовать", async () => {
				await request("approve_leave", { name: row.name });
				refresh();
			});
		}
		if ((row.actions || []).includes("print")) widget.add_inner_button("Печать", () => window.print());
		if (row.history?.length || row.versions?.length) {
			const history = $("<details>").appendTo(body);
			$("<summary>").text("История").appendTo(history);
			for (const item of row.history || []) {
				$("<p>").text([item.creation, item.comment_type,
					frappe.utils.html2text(item.content || "")].filter(Boolean).join(" · ")).appendTo(history);
			}
			for (const item of row.versions || []) {
				let changes;
				try { changes = JSON.parse(item.changes)?.changed; } catch { changes = []; }
				const text = (changes || []).map(([field, from, to]) => field + " · " + (from ?? "")
					+ " → " + (to ?? "")).join("\n");
				if (text) $("<pre>").text(item.creation + "\n" + text).appendTo(history);
			}
		}
	}

	async function chart(widget, view, rows) {
		const data = rows.filter((row) => row.docstatus !== 2 && row.from_date && row.to_date);
		if (!data.length) return;
		const main = widget.main;
		if (view === "calendar") {
			await frappe.require([
				"assets/frappe/js/lib/fullcalendar/fullcalendar.min.css",
				"assets/frappe/js/lib/fullcalendar/fullcalendar.min.js",
				"assets/frappe/js/lib/fullcalendar/locale-all.js",
			]);
			$("<div>").appendTo(main).fullCalendar({
				locale: frappe.boot.lang || "ru",
				defaultDate: data[0].from_date,
				editable: false,
				events: data.map((row) => ({
					title: row.plan_title, allDay: true, start: row.from_date,
					end: frappe.datetime.add_days(row.to_date, 1), color: row.color,
				})),
				eventClick: (event) => {
					const original = data.find((row) => row.plan_title === event.title);
					if (original) frappe.set_route(...route("leave", original.name));
				},
			});
		} else if (view === "gantt") {
			await frappe.require("list.bundle.js");
			if (!window.Gantt) return;
			const node = $("<div>").addClass("gantt-modern").appendTo(main);
			new Gantt(node[0], data.map((row) => ({
				id: row.name, name: frappe.utils.escape_html(row.plan_title),
				start: row.from_date, end: row.to_date, progress: row.plan_status === "Согласован" ? 100 : 0,
			})), { view_mode: "Month", readonly: true, read_only: true,
				on_click: (task) => frappe.set_route(...route("leave", task.id)) });
		}
	}

	async function display(wrapper) {
		const [, kind, item] = frappe.get_route();
		const type = labels[kind] ? kind : "directory";
		const widget = wrapper.staff_records_page;
		widget.clear_primary_action();
		widget.clear_inner_toolbar();
		widget.main.empty();
		widget.set_title(labels[type]);
		const refresh = () => display(wrapper);
		const isChart = type === "leave" && ["calendar", "gantt"].includes(item?.toLowerCase());
		const add = item === "new" || item?.startsWith("new-");
		if (item && !isChart && !add) {
			const row = await request("read_record", { kind: type, name: item });
			if (row) detail(widget, type, row, refresh);
			return;
		}
		const args = frappe.route_options || {};
		const params = new URLSearchParams(window.location.search);
		const employee = args.employee || params.get("employee");
		const result = await request("list_records", {
			kind: type, employee: Array.isArray(employee) ? JSON.stringify(employee) : employee,
			employees_only: type === "directory" && params.get("employees_only") === "1",
		});
		if (!result) return;
		if (result.create) {
			widget.set_primary_action("Создать", () => record_form(widget, type, null, refresh));
			if (add) record_form(widget, type, null, refresh);
		}
		if (type === "directory") {
			const only = params.get("employees_only") === "1";
			widget.add_inner_button(only ? "Все карточки справочника" : "Только сотрудники", () => {
				const target = new URL(window.location.href);
				if (only) target.searchParams.delete("employees_only");
				else target.searchParams.set("employees_only", "1");
				window.location.assign(target);
			});
		}
		if (type === "leave") {
			for (const [view, label] of [["calendar", "Календарь"], ["gantt", "Гант"]]) {
				widget.add_inner_button(label, () => {
					frappe.route_options = { employee };
					frappe.set_route(...route(type, view));
				});
			}
		}
		if (isChart) await chart(widget, item.toLowerCase(), result.records);
		const search = $("<input>").attr({ type: "search", placeholder: "Поиск", "aria-label": "Поиск" })
			.addClass("form-control").appendTo(widget.main);
		const list = $("<ul>").addClass("list-unstyled").appendTo(widget.main);
		for (const row of result.records) {
			const label = row[fields[type][0][0]];
			const li = $("<li>").addClass("py-2").appendTo(list);
			open_link(label, "/app/" + route(type, encodeURIComponent(row.name)).join("/"), li);
			if (type === "leave") $("<span>").text(" · " + row.from_date + " — " + row.to_date).appendTo(li);
			li.data("search-text", Object.values(row).join(" ").toLowerCase());
		}
		search.on("input", () => {
			const q = search.val().trim().toLowerCase();
			list.children().each((i, node) => $(node).toggle($(node).data("search-text").includes(q)));
		});
	}

	frappe.pages[PAGE].on_page_load = (wrapper) => {
		wrapper.staff_records_page = frappe.ui.make_app_page({ parent: wrapper, title: "Портал сотрудников", single_column: true });
	};
	frappe.pages[PAGE].on_page_show = (wrapper) => display(wrapper);
})();
