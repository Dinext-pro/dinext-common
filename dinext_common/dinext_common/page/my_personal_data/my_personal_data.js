frappe.pages["my-personal-data"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("My Personal Data"), single_column: true });
	const main = $(page.main).addClass("frappe-card");
	const tabs = $('<div class="form-tabs-list d-none"><ul class="nav form-tabs" role="tablist"></ul></div>').appendTo(main);
	const content = $('<div class="tab-content"></div>').appendTo(main);
	const status = $('<p class="text-muted px-4 pt-4 d-none" role="status"></p>').appendTo(main);
	const consent = makeTab("consents", __("Privacy consents"));
	const exports = makeTab("exports", __("Personal Data Downloads"));
	const policies = $("<div>").appendTo(consent.panel);
	const history = $("<section data-personal-data-history>").appendTo(consent.panel);
	$('<h4 class="mb-3">').text(__("Consent History")).appendTo(history);
	const historyEmpty = $("<p class='text-muted d-none'>").text(__("You have no consent decisions yet.")).appendTo(history);
	const historyTable = $("<div>").appendTo(history);
	const more = button(__("Load more")).addClass("mt-3 d-none").appendTo(history);

	$("<p class='text-muted'>").text(__(
		"Request a JSON copy of your personal data. Return to this page to download the file when it is ready."
	)).appendTo(exports.panel);
	const requestButton = button(__("Request Data"), "btn-primary").addClass("mr-2").appendTo(exports.panel);
	button(__("Refresh")).appendTo(exports.panel).on("click", refresh);
	const requestsEmpty = $("<p class='text-muted mt-3'>").text(__("You have no personal data requests yet.")).appendTo(exports.panel);
	const requestsTable = $("<div class='mt-3'>").appendTo(exports.panel);

	const historyColumns = [
		column(__("Date"), 175), column(__("Policy"), 225), column(__("Consent version"), 115),
		column(__("Consent action"), 160), column(__("Terms"), 120, html => html),
	];
	const requestColumns = [
		column(__("Requested On"), 220), column(__("Status"), 175), column(__("Download"), 150, html => html),
	];
	const requestStatuses = { Queued: __("Queued"), Ready: __("Ready"), Failed: __("Failed", null, "Personal Data Export Status") };
	let historyRows = [];
	let requestRows = [];
	let cursor;
	let historyGrid;
	let requestGrid;
	let revision = 0;

	function makeTab(key, label) {
		const id = "personal-data-" + key;
		const link = $('<button type="button" class="nav-link" role="tab" data-toggle="tab">')
			.attr({ id: id + "-tab", "data-target": "#" + id, "aria-controls": id }).text(label);
		const item = $('<li class="nav-item d-none">').append(link).appendTo(tabs.find("ul"));
		const panel = $('<section class="tab-pane p-4" role="tabpanel">')
			.attr({ id, "aria-labelledby": id + "-tab" }).appendTo(content);
		return { link, item, panel };
	}

	function button(label, style = "btn-default") {
		return $('<button type="button" class="btn btn-sm">').addClass(style).text(label);
	}

	function column(name, width, format = frappe.utils.escape_html) {
		return { name, width, format, editable: false, sortable: false, dropdown: false, focusable: false };
	}

	function dataTable(table, grid, columns, rows) {
		if (!rows.length) {
			grid?.destroy();
			return undefined;
		}
		if (grid) {
			grid.refresh(rows);
			return grid;
		}
		return new frappe.DataTable(table.get(0), {
			columns, data: rows, layout: "fluid", serialNoColumn: false, noDataMessage: __("No Data"),
		});
	}

	function read(method, args) {
		return frappe.call({ method: "dinext_common.infosec.personal_data." + method, args, type: "GET" })
			.then(({ message }) => message);
	}

	function showStatus(message) {
		status.text(message || "").toggleClass("d-none", !message);
	}

	function decisionLabel(action) {
		return { accept: __("Consent given"), withdraw: __("Consent withdrawn") }[action] || __("Awaiting your decision");
	}

	function showTabs(summary) {
		const available = summary.privacy_controls || summary.subject_exports;
		tabs.toggleClass("d-none", !available);
		consent.item.toggleClass("d-none", !summary.privacy_controls);
		exports.item.toggleClass("d-none", !summary.subject_exports);
		if (summary.privacy_controls && consent.link.hasClass("active")) return;
		if (summary.subject_exports && exports.link.hasClass("active")) return;
		if (summary.privacy_controls) consent.link.tab("show");
		else if (summary.subject_exports) exports.link.tab("show");
	}

	function renderPolicies(items) {
		policies.empty();
		if (!items.length) {
			$('<p class="text-muted">').text(__("No published consent terms apply to your account.")).appendTo(policies);
		}
		for (const entry of items) {
			const card = $('<section class="border rounded p-3 mb-4">').attr("data-consent-policy", entry.policy).appendTo(policies);
			$("<h4>").text(entry.purpose).appendTo(card);
			$('<p class="text-muted">').text(__("Version {0}", [entry.revision])).appendTo(card);
			$('<p class="text-break">').css("white-space", "pre-wrap").text(entry.terms).appendTo(card);
			$('<p role="status">').text(decisionLabel(entry.action)).appendTo(card);
			const action = entry.action === "accept" ? "withdraw" : "accept";
			const label = action === "accept" ? __("Give consent") : __("Withdraw consent");
			const decision = button(label, action === "accept" ? "btn-primary" : "btn-default").appendTo(card);
			decision.on("click", async () => {
				decision.prop("disabled", true);
				try {
					await frappe.xcall("dinext_common.infosec.privacy_consent.set_decision", {
						policy: entry.policy, version: entry.version, expected_revision: entry.decision_revision, action,
					});
				} catch {
					// Frappe shows the server message. Reload before the user can act on stale terms.
				} finally {
					await refresh();
					decision.prop("disabled", false);
				}
			});
		}
	}

	function renderHistory() {
		if (!consent.link.hasClass("active")) return;
		historyEmpty.toggleClass("d-none", Boolean(historyRows.length));
		const rows = historyRows.map((entry) => [
			frappe.datetime.str_to_user(entry.creation), entry.purpose ? `${entry.purpose} (${entry.policy})` : entry.policy, String(entry.version_number ?? ""),
			decisionLabel(entry.action), button(__("View terms")).attr("data-decision-name", entry.name).get(0).outerHTML,
		]);
		historyGrid = dataTable(historyTable, historyGrid, historyColumns, rows);
	}

	async function loadHistory(nextCursor, summaryRevision = revision) {
		more.prop("disabled", true);
		try {
			const result = await read("get_consent_history", nextCursor ? { cursor: nextCursor } : undefined);
			if (summaryRevision !== revision) return;
			historyRows = nextCursor ? historyRows.concat(result.rows) : result.rows;
			cursor = result.next_cursor;
			more.toggleClass("d-none", !cursor);
			renderHistory();
		} catch {
			if (summaryRevision === revision) showStatus(__("Could not load consent history. Refresh the page to try again."));
		} finally {
			if (summaryRevision === revision) more.prop("disabled", false);
		}
	}

	function renderRequests() {
		if (!exports.link.hasClass("active")) return;
		requestsEmpty.toggleClass("d-none", Boolean(requestRows.length));
		const rows = requestRows.map((entry) => [
			frappe.datetime.str_to_user(entry.creation), requestStatuses[entry.status] || "",
			entry.status === "Ready"
				? button(__("Download JSON")).attr("data-request-name", entry.name).get(0).outerHTML
				: "",
		]);
		requestGrid = dataTable(requestsTable, requestGrid, requestColumns, rows);
	}

	async function refresh() {
		const summaryRevision = ++revision;
		showStatus(__("Loading…"));
		try {
			const summary = await read("get_summary");
			if (summaryRevision !== revision) return;
			requestRows = summary.requests;
			showTabs(summary);
			if (!summary.privacy_controls && !summary.subject_exports) {
				content.addClass("d-none");
				showStatus(__("Personal data self-service is disabled."));
				return;
			}
			content.removeClass("d-none");
			showStatus();
			if (summary.subject_exports) renderRequests();
			if (summary.privacy_controls) {
				renderPolicies(summary.consents);
				await loadHistory(null, summaryRevision);
			}
		} catch {
			if (summaryRevision !== revision) return;
			content.addClass("d-none");
			showStatus(__("Could not load personal data. Refresh the page to try again."));
		}
	}

	consent.link.on("shown.bs.tab", renderHistory);
	exports.link.on("shown.bs.tab", renderRequests);
	more.on("click", () => loadHistory(cursor));
	historyTable.on("click", "button[data-decision-name]", async (event) => {
		const viewButton = $(event.currentTarget).prop("disabled", true);
		try {
			const terms = await read("get_consent_terms", { decision_name: viewButton.attr("data-decision-name") });
			const dialog = new frappe.ui.Dialog({
				title: frappe.utils.escape_html(terms.purpose),
				fields: [{ fieldtype: "HTML", fieldname: "terms" }],
			});
			const body = dialog.fields_dict.terms.$wrapper;
			$('<p class="text-muted">').text(__("Version {0}", [terms.revision])).appendTo(body);
			$('<p class="text-break">').css("white-space", "pre-wrap").text(terms.terms).appendTo(body);
			dialog.show();
		} catch {
			showStatus(__("Could not load the recorded consent terms."));
		} finally {
			viewButton.prop("disabled", false);
		}
	});
	requestButton.on("click", async () => {
		requestButton.prop("disabled", true);
		try {
			await frappe.xcall("dinext_common.infosec.privacy_export.request_export");
			await refresh();
		} catch {
			showStatus(__("Could not request a personal data export."));
		} finally {
			requestButton.prop("disabled", false);
		}
	});
	requestsTable.on("click", "button[data-request-name]", async (event) => {
		const downloadButton = $(event.currentTarget).prop("disabled", true);
		try {
			const query = new URLSearchParams({ request_name: downloadButton.attr("data-request-name") });
			const response = await fetch("/api/method/dinext_common.infosec.privacy_export.download?" + query, { cache: "no-store" });
			if (!response.ok || !response.headers.has("Content-Disposition")) {
				showStatus(__("Could not download the file. Refresh the list or request a new export."));
				return;
			}
			const url = URL.createObjectURL(await response.blob());
			const link = Object.assign(document.createElement("a"), { href: url, download: "personal-data.json" });
			link.click();
			setTimeout(() => URL.revokeObjectURL(url), 1000);
		} catch {
			showStatus(__("Could not download the file. Refresh the list or request a new export."));
		} finally {
			downloadButton.prop("disabled", false);
		}
	});
	wrapper.refresh_personal_data = refresh;
};

frappe.pages["my-personal-data"].on_page_show = (wrapper) => wrapper.refresh_personal_data();
