const api = "dinext_common.portal.staff_records.";
const { el, button, empty } = dinext_common.dashboard.insights;

function request(method, args) {
	return frappe.xcall(api + method, args);
}

function fields(kind) {
	if (kind === "certificate") {
		return [
			{ fieldname: "certificate_title", label: __("Certificate"), fieldtype: "Data", reqd: 1 },
			{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee", reqd: 1 },
			{ fieldname: "training_event", label: __("Training Event"), fieldtype: "Link", options: "Training Event", reqd: 1 },
			{ fieldname: "issued_on", label: __("Date of Issue"), fieldtype: "Date", reqd: 1 },
			{ fieldname: "training_result", label: __("Training Result"), fieldtype: "Link", options: "Training Result", read_only: 1 },
		];
	}
	return [
		{ fieldname: "plan_title", label: __("Title"), fieldtype: "Data", reqd: 1 },
		{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee", reqd: 1 },
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1 },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1 },
		{ fieldname: "source_leave", label: __("Leave Application"), fieldtype: "Link", options: "Leave Application", read_only: 1 },
	];
}

function uploadCertificate(record, refresh) {
	const input = document.createElement("input");
	input.type = "file";
	input.accept = ".pdf,application/pdf";
	input.addEventListener("change", async () => {
		if (!input.files.length) return;
		const body = new FormData();
		body.append("file", input.files[0]);
		body.append("kind", "certificate");
		body.append("name", record.name);
		const response = await fetch("/api/method/" + api + "upload_attachment", {
			method: "POST",
			headers: { "X-Frappe-CSRF-Token": frappe.csrf_token },
			body,
		});
		if (!response.ok) {
			frappe.msgprint(__("Could not upload the certificate."));
			return;
		}
		refresh();
	});
	input.click();
}

function recordDialog(kind, record, refresh) {
	const actions = record.actions || [];
	const writable = !record.name || actions.includes("write");
	const title = record.certificate_title || record.plan_title ||
		(kind === "certificate" ? __("Training Certificate") : __("Planned Leave"));
	const dialog = new frappe.ui.Dialog({
		title: frappe.utils.escape_html(title),
		fields: fields(kind).map((field) => ({
			...field,
			default: record[field.fieldname],
			read_only: field.read_only || !writable,
			hidden: field.read_only && !record[field.fieldname],
		})),
	});
	function finish() {
		dialog.hide();
		refresh();
	}
	if (writable) {
		dialog.set_primary_action(__("Save"), async (values) => {
			await request("save_record", { kind, name: record.name, values: JSON.stringify(values) });
			finish();
		});
	}
	if (kind === "certificate" && record.certificate_file) {
		const download = el(dialog.body, "a", __("Download PDF"), "btn btn-default btn-sm");
		download.href = "/api/method/" + api + "download_certificate?" + new URLSearchParams({ name: record.name });
	}
	if (kind === "certificate" && record.name && writable) {
		dialog.add_custom_action(__("Attach PDF"), () => uploadCertificate(record, finish));
	}
	if (actions.includes("submit")) {
		dialog.add_custom_action(__("Approve"), async () => {
			await request("approve_leave", { name: record.name });
			finish();
		});
	}
	dialog.show();
}

export async function openPortalRecord(kind, name, refresh) {
	recordDialog(kind, await request("read_record", { kind, name }), refresh);
}

export async function openCertificates(employee) {
	const options = { kind: "certificate", employee };
	const dialog = new frappe.ui.Dialog({
		title: __("Training Certificates"),
		fields: [{ fieldname: "certificates", fieldtype: "HTML" }],
	});
	const content = dialog.fields_dict.certificates.$wrapper.get(0);
	async function refresh() {
		const result = await request("list_records", options);
		content.replaceChildren();
		if (!result.records.length) empty(content, __("No training certificates"));
		const list = el(content, "ul", "", "list-group list-group-flush");
		for (const record of result.records) {
			const row = el(list, "li", "", "list-group-item px-0 py-2 bg-transparent");
			button(row, record.certificate_title, () => openPortalRecord("certificate", record.name, refresh),
				"btn btn-link btn-sm");
			el(row, "span", frappe.datetime.str_to_user(record.issued_on), "text-muted ml-2");
		}
		if (result.create) {
			dialog.set_primary_action(__("Create"), () => recordDialog("certificate", { employee }, refresh));
		}
	}
	await refresh();
	dialog.show();
}

export async function openLeaveCalendar(employees, date, refreshWidget) {
	await frappe.require([
		"assets/frappe/js/lib/fullcalendar/fullcalendar.min.css",
		"assets/frappe/js/lib/fullcalendar/fullcalendar.min.js",
		"assets/frappe/js/lib/fullcalendar/locale-all.js",
	]);
	const dialog = new frappe.ui.Dialog({
		title: __("Planned Leave Calendar"),
		size: "extra-large",
		fields: [{ fieldname: "calendar", fieldtype: "HTML" }],
	});
	const calendar = dialog.fields_dict.calendar.$wrapper;
	async function refresh() {
		const result = await request("list_records", { kind: "leave", employee: JSON.stringify(["in", employees]) });
		if (calendar.data("fullCalendar")) calendar.fullCalendar("destroy");
		if (!dialog.display) return;
		calendar.fullCalendar({
			locale: frappe.boot.lang || "en",
			defaultDate: date,
			events: result.records.filter((period) => period.docstatus !== 2).map((period) => ({
				id: period.name,
				title: period.plan_title,
				allDay: true,
				start: period.from_date,
				end: frappe.datetime.add_days(period.to_date, 1),
				color: period.color,
			})),
			eventClick: (event) => openPortalRecord("leave", event.id, changed),
		});
		if (result.create) {
			dialog.set_primary_action(__("Create"), () => recordDialog("leave", {}, changed));
		}
	}
	function changed() {
		date = calendar.fullCalendar("getDate").format("YYYY-MM-DD");
		refreshWidget();
		return refresh();
	}
	dialog.onhide = () => {
		if (calendar.data("fullCalendar")) calendar.fullCalendar("destroy");
	};
	dialog.$wrapper.one("shown.bs.modal", refresh);
	dialog.show();
}
