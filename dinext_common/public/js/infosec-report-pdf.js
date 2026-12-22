// Copyright (c) 2026, Dinext and contributors
// For license information, please see license.txt

(() => {
	const report_identity = Symbol("report identity");

	async function download_report_pdf(html, options, report_name) {
		const body = new FormData();
		body.set("html", html);
		body.set("report_name", report_name);
		if (options.orientation) body.set("orientation", options.orientation);

		try {
			const response = await fetch("/api/method/frappe.utils.print_format.report_to_pdf", {
				method: "POST",
				body,
				headers: { "X-Frappe-CSRF-Token": frappe.csrf_token },
			});
			if (!response.ok || !response.headers.get("Content-Type")?.startsWith("application/pdf")) {
				frappe.msgprint(__("PDF generation failed"));
				return;
			}
			const url = URL.createObjectURL(await response.blob());
			const link = document.createElement("a");
			link.href = url;
			link.download = options.report_name || "report.pdf";
			document.body.appendChild(link);
			try {
				link.click();
			} finally {
				link.remove();
				setTimeout(() => URL.revokeObjectURL(url), 0);
			}
		} catch {
			frappe.msgprint(__("PDF generation failed"));
		}
	}

	function audit_report_pdf() {
		const prototype = frappe.views?.QueryReport?.prototype;
		if (!prototype?.pdf_report || !frappe.render_pdf) return;

		const pdf_report = prototype.pdf_report;
		const render_pdf = frappe.render_pdf;
		prototype.pdf_report = function (settings) {
			return pdf_report.call(this, { ...settings, [report_identity]: this.report_name });
		};
		frappe.render_pdf = function (html, options) {
			const report_name = options?.[report_identity];
			if (report_name) return download_report_pdf(html, options, report_name);
			return render_pdf.apply(this, arguments);
		};
	}

	if (frappe.views?.QueryReport) {
		audit_report_pdf();
	} else {
		$(document).one("app_ready", audit_report_pdf);
	}
})();
