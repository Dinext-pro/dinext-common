frappe.provide("dinext_common.privacy_consents");

(() => {
	const personalData = "dinext_common.infosec.personal_data.";
	let active = false;

	function readSummary(reminder_only) {
		return frappe.call({
			method: personalData + "get_summary",
			type: "GET",
			args: { reminder_only },
			quiet: true,
		}).then(({ message }) => message);
	}

	function decisionLabel(action) {
		return {
			accept: __("Consent given"),
			withdraw: __("Consent withdrawn"),
		}[action] || __("Awaiting your decision");
	}

	async function open({ reminder_only = false, on_decision } = {}) {
		if (active) return;
		active = true;
		try {
			const summary = await readSummary(reminder_only);
			if (!summary.privacy_controls || (reminder_only && !summary.consents.length)) {
				active = false;
				return;
			}
			showDialog(summary.consents, reminder_only, on_decision);
		} catch (error) {
			active = false;
			throw error;
		}
	}

	function showDialog(items, reminderOnly, onDecision) {
		const dialog = new frappe.ui.Dialog({
			title: __("Privacy consents"),
			size: "large",
			// Bootstrap ignores dismissal during the opening transition.
			animate: false,
			fields: [{ fieldtype: "HTML", fieldname: "policies" }],
		});
		const body = dialog.get_field("policies").$wrapper;
		dialog.$wrapper.one("hidden.bs.modal", () => {
			active = false;
			dialog.$wrapper.remove();
		});

		async function commit(write, failureMessage) {
			body.find("button, input").prop("disabled", true);
			try {
				await write();
			} catch (error) {
				if (error?.responseJSON?.exc_type === "TimestampMismatchError") {
					try {
						items = (await readSummary(false)).consents;
					} catch {
						frappe.show_alert({ message: __("Could not load privacy consents."), indicator: "orange" });
					}
				} else {
					frappe.show_alert({ message: failureMessage, indicator: "orange" });
				}
			}
			if (dialog.display) render();
		}

		function policyFields(item, index) {
			const action = item.action === "accept" ? "withdraw" : "accept";
			const fields = [
				{ fieldtype: "Section Break", fieldname: `policy_${index}`, label: frappe.utils.escape_html(item.purpose) },
				{ fieldtype: "HTML", fieldname: `terms_${index}` },
				{
					fieldtype: "Button",
					fieldname: `decision_${index}`,
					label: action === "accept" ? __("Give consent") : __("Withdraw consent"),
					primary: action === "accept",
					click: () => commit(async () => {
						const result = await frappe.call({
							method: "dinext_common.infosec.privacy_consent.set_decision",
							type: "POST",
							args: { policy: item.policy, version: item.version, action, expected_revision: item.decision_revision },
						});
						item.action = result.message.action;
						item.decision_revision = result.message.revision;
						onDecision?.();
					}, __("Your decision could not be saved.")),
				},
			];
			if (!item.action) {
				fields.push({
					fieldtype: "Check",
					fieldname: `reminder_${index}`,
					label: __("Don't remind me again"),
				});
			}
			return fields;
		}

		function render() {
			body.empty();
			const visible = reminderOnly
				? items.filter((item) => !item.action && !item.reminder_suppressed)
				: items;
			if (!visible.length) {
				if (reminderOnly) {
					dialog.hide();
				} else {
					$("<p>").text(__("No published consent terms apply to your account.")).appendTo(body);
				}
				return;
			}

			const group = new frappe.ui.FieldGroup({
				parent: body,
				no_submit_on_enter: true,
				fields: visible.flatMap(policyFields),
			});
			group.make();
			for (const [index, item] of visible.entries()) {
				const terms = group.get_field(`terms_${index}`).$wrapper;
				terms.closest(".form-section").attr("data-consent-policy", item.policy);
				$('<p class="text-muted">').text(__("Version {0}", [item.revision])).appendTo(terms);
				$('<p class="text-break">').css("white-space", "pre-wrap").text(item.terms).appendTo(terms);
				$('<p role="status">').text(decisionLabel(item.action)).appendTo(terms);

				const check = group.get_field(`reminder_${index}`);
				if (check) {
					check.set_input(Number(item.reminder_suppressed));
					check.df.onchange = () => commit(async () => {
						const result = await frappe.call({
							method: personalData + "set_consent_reminder",
							type: "POST",
							args: { policy: item.policy, version: item.version, suppressed: Boolean(check.get_value()) },
						});
						item.reminder_suppressed = result.message.reminder_suppressed;
					}, __("Could not save the reminder setting."));
				}
			}
		}

		render();
		dialog.show();
	}

	dinext_common.privacy_consents.open = open;

	// The Desk page container closes open dialogs during navigation.
	$(document).one("page-change", async () => {
		if (!frappe.boot.dinext_privacy_consent_notice) return;
		try {
			await open({ reminder_only: true });
		} catch {
			frappe.show_alert({ message: __("Could not load privacy consents."), indicator: "orange" });
		}
	});
})();
